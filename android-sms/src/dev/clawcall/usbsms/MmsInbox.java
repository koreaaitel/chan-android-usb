package dev.clawcall.usbsms;

import android.Manifest;
import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.Context;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.os.SystemClock;
import android.provider.Telephony;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.Set;
import java.util.UUID;

/** Imports newly downloaded text-only MMS from the platform messaging inbox. */
final class MmsInbox {
    private static final String RETRIEVE_CONFIRMATION = "132";
    private static final String FROM_ADDRESS = "137";
    private static final int TEXT_LIMIT = 4000;
    private static long nextScan;

    private MmsInbox() {}

    static synchronized void scan(Context context, SmsStore store) {
        if (context.checkSelfPermission(Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED) return;
        if (SystemClock.elapsedRealtime() < nextScan) return;
        nextScan = SystemClock.elapsedRealtime() + 1000;
        try {
            ContentResolver resolver = context.getContentResolver();
            long cursor = store.mmsCursor();
            if (cursor < 0) {
                try (Cursor latest = resolver.query(Telephony.Mms.Inbox.CONTENT_URI, new String[]{"_id"}, null, null, "_id DESC")) {
                    if (latest != null) store.initializeMms(latest.moveToFirst() ? latest.getLong(0) : 0);
                }
                return;
            }
            Set<Long> imported = store.importedMms();
            try (Cursor rows = resolver.query(Telephony.Mms.Inbox.CONTENT_URI, new String[]{"_id"},
                    "_id>? AND " + Telephony.Mms.MESSAGE_TYPE + "=?", new String[]{Long.toString(cursor), RETRIEVE_CONFIRMATION}, "_id ASC")) {
                int processed = 0;
                while (rows != null && processed < 20 && rows.moveToNext()) {
                    long id = rows.getLong(0);
                    if (imported.contains(id)) continue;
                    String body = readText(resolver, id);
                    if (body == null) continue;
                    if (body.isEmpty()) {
                        store.importMms(id, null, null, null);
                        processed++;
                        continue;
                    }
                    String address = sender(resolver, id);
                    if (address == null || address.isEmpty()) continue;
                    store.importMms(id, UUID.randomUUID().toString(), address, body);
                    processed++;
                }
            }
        } catch (SecurityException | IllegalArgumentException unavailable) {
            // Some devices restrict MMS provider access even when SMS reception works.
        }
    }

    private static String readText(ContentResolver resolver, long message) {
        StringBuilder text = new StringBuilder();
        try (Cursor parts = resolver.query(Telephony.Mms.Part.getPartUriForMessage(Long.toString(message)),
                new String[]{"_id", Telephony.Mms.Part.CONTENT_TYPE, Telephony.Mms.Part.TEXT, Telephony.Mms.Part.CHARSET},
                null, null, Telephony.Mms.Part.SEQ + " ASC")) {
            if (parts == null || !parts.moveToFirst()) return null;
            do {
                String type = parts.getString(1);
                if ("application/smil".equals(type)) continue;
                if (!"text/plain".equals(type)) return ""; // Skip MMS with attachments.
                String part = parts.getString(2);
                if (part == null) part = readFile(resolver, parts.getLong(0), parts.getInt(3));
                if (part == null) return null;
                text.append(part);
                if (text.length() > TEXT_LIMIT) return "";
            } while (parts.moveToNext());
        }
        return text.toString();
    }

    private static String readFile(ContentResolver resolver, long part, int mibCharset) {
        try (InputStream input = resolver.openInputStream(ContentUris.withAppendedId(Telephony.Mms.Part.CONTENT_URI, part))) {
            if (input == null) return null;
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            byte[] buffer = new byte[512];
            int size;
            while ((size = input.read(buffer)) > 0) {
                if (bytes.size() + size > TEXT_LIMIT) return "";
                bytes.write(buffer, 0, size);
            }
            byte[] data = bytes.toByteArray();
            return new String(data, charset(mibCharset));
        } catch (IOException error) {
            return null;
        }
    }

    private static Charset charset(int mibCharset) {
        switch (mibCharset) {
            case 4: return StandardCharsets.ISO_8859_1;
            case 38: return Charset.forName("EUC-KR");
            case 1000:
            case 1013: return StandardCharsets.UTF_16BE;
            case 1015: return StandardCharsets.UTF_16;
            default: return StandardCharsets.UTF_8;
        }
    }

    private static String sender(ContentResolver resolver, long message) {
        try (Cursor from = resolver.query(Telephony.Mms.Addr.getAddrUriForMessage(Long.toString(message)),
                new String[]{Telephony.Mms.Addr.ADDRESS}, Telephony.Mms.Addr.TYPE + "=?", new String[]{FROM_ADDRESS}, null)) {
            if (from == null || !from.moveToFirst()) return null;
            String address = from.getString(0);
            if (address != null && address.endsWith("/TYPE=PLMN")) return address.substring(0, address.length() - 10);
            return address;
        }
    }
}
