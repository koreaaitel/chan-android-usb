package dev.clawcall.usbsms;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.DatabaseUtils;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONException;
import org.json.JSONObject;

final class SmsStore extends SQLiteOpenHelper {
    private static SmsStore instance;

    static synchronized SmsStore open(Context context) {
        if (instance == null) instance = new SmsStore(context.getApplicationContext());
        return instance;
    }

    private SmsStore(Context context) {
        super(context, "usb-sms.db", null, 3);
    }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE event (seq INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL)");
        db.execSQL("CREATE TABLE outgoing (id TEXT PRIMARY KEY, address TEXT NOT NULL, parts INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, transport TEXT NOT NULL DEFAULT 'sms')");
        db.execSQL("CREATE TABLE result (id TEXT NOT NULL, part INTEGER NOT NULL, code INTEGER NOT NULL, PRIMARY KEY(id, part))");
        db.execSQL("CREATE TABLE mms_cursor (id INTEGER PRIMARY KEY CHECK(id=1), latest INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE mms_seen (id INTEGER PRIMARY KEY)");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        if (oldVersion == 1) {
            db.execSQL("ALTER TABLE outgoing ADD COLUMN transport TEXT NOT NULL DEFAULT 'sms'");
            db.execSQL("CREATE TABLE mms_cursor (id INTEGER PRIMARY KEY CHECK(id=1), latest INTEGER NOT NULL)");
        }
        if (oldVersion <= 2) db.execSQL("CREATE TABLE mms_seen (id INTEGER PRIMARY KEY)");
    }

    private static void event(SQLiteDatabase db, String kind, String id, String address, String body, int parts, String error, String transport) {
        try {
            JSONObject json = new JSONObject().put("event", kind).put("id", id).put("address", address)
                    .put("body", body).put("parts", Integer.toString(parts)).put("error", error).put("transport", transport);
            ContentValues row = new ContentValues();
            row.put("payload", json.toString());
            db.insertOrThrow("event", null, row);
        } catch (JSONException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    void incoming(String id, String address, String message, int parts) {
        event(getWritableDatabase(), "received", id, address, message, parts, "", "sms");
    }

    boolean reserve(String id, String address, int parts, String transport) {
        ContentValues row = new ContentValues();
        row.put("id", id);
        row.put("address", address);
        row.put("parts", parts);
        row.put("transport", transport);
        return getWritableDatabase().insertWithOnConflict("outgoing", null, row, SQLiteDatabase.CONFLICT_IGNORE) != -1;
    }

    void result(String id, int part, int code) {
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try (Cursor outgoing = db.rawQuery("SELECT address, parts, transport FROM outgoing WHERE id=? AND done=0", new String[]{id})) {
            if (outgoing.moveToFirst()) {
                String address = outgoing.getString(0);
                int parts = outgoing.getInt(1);
                String transport = outgoing.getString(2);
                if (part < 0) {
                    finish(db, id, address, parts, "dispatch", transport);
                } else if (part < parts) {
                    ContentValues row = new ContentValues();
                    row.put("id", id);
                    row.put("part", part);
                    row.put("code", code);
                    db.insertWithOnConflict("result", null, row, SQLiteDatabase.CONFLICT_IGNORE);
                    if (DatabaseUtils.longForQuery(db, "SELECT COUNT(*) FROM result WHERE id=?", new String[]{id}) == parts) {
                        try (Cursor failure = db.rawQuery("SELECT code FROM result WHERE id=? AND code<>0 ORDER BY part LIMIT 1", new String[]{id})) {
                            finish(db, id, address, parts, failure.moveToFirst() ? Integer.toString(failure.getInt(0)) : "", transport);
                        }
                    }
                }
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    private static void finish(SQLiteDatabase db, String id, String address, int parts, String error, String transport) {
        db.execSQL("UPDATE outgoing SET done=1, address='' WHERE id=?", new String[]{id});
        db.delete("result", "id=?", new String[]{id});
        event(db, error.isEmpty() ? "sent" : "failed", id, address, "", parts, error, transport);
    }

    long mmsCursor() {
        try (Cursor row = getReadableDatabase().rawQuery("SELECT latest FROM mms_cursor WHERE id=1", null)) {
            return row.moveToFirst() ? row.getLong(0) : -1;
        }
    }

    void initializeMms(long latest) {
        getWritableDatabase().execSQL("INSERT OR IGNORE INTO mms_cursor(id,latest) VALUES(1,?)", new Object[]{latest});
    }

    Set<Long> importedMms() {
        Set<Long> rows = new HashSet<>();
        try (Cursor cursor = getReadableDatabase().rawQuery("SELECT id FROM mms_seen", null)) {
            while (cursor.moveToNext()) rows.add(cursor.getLong(0));
        }
        return rows;
    }

    void importMms(long message, String id, String address, String body) {
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            ContentValues row = new ContentValues();
            row.put("id", message);
            if (db.insertWithOnConflict("mms_seen", null, row, SQLiteDatabase.CONFLICT_IGNORE) != -1 && id != null) {
                event(db, "received", id, address, body, 1, "", "lms");
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    JSONObject next() throws JSONException {
        try (Cursor next = getReadableDatabase().rawQuery("SELECT seq, payload FROM event ORDER BY seq LIMIT 1", null)) {
            if (!next.moveToFirst()) return new JSONObject();
            return new JSONObject(next.getString(1)).put("seq", next.getLong(0));
        }
    }

    void acknowledge(long sequence) {
        getWritableDatabase().delete("event", "seq=?", new String[]{Long.toString(sequence)});
    }
}
