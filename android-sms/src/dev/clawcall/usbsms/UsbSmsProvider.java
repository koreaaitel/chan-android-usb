package dev.clawcall.usbsms;

import android.app.PendingIntent;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.telephony.SmsManager;
import android.util.Base64;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import org.json.JSONException;
import org.json.JSONObject;

public final class UsbSmsProvider extends ContentProvider {
    private static final int BASE64 = Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING;
    private static final int SHELL_UID = 2000;

    @Override public boolean onCreate() { return true; }

    @Override public Bundle call(String method, String argument, Bundle extras) {
        Context context = getContext();
        context.enforceCallingPermission("android.permission.DUMP", "USB SMS shell access required");
        if (Binder.getCallingUid() != SHELL_UID && Binder.getCallingUid() != 0) {
            throw new SecurityException("USB SMS requires the authorized ADB shell");
        }
        long caller = Binder.clearCallingIdentity();
        try {
            if ("caller_id".equals(method)) {
                return response(new JSONObject().put("number", IncomingCaller.takeNumber(context)));
            }
            SmsStore store = SmsStore.open(context);
            switch (method) {
                case "peek":
                    JSONObject available = store.next();
                    if (available.length() != 0) return response(available);
                    MmsInbox.scan(context, store);
                    return response(store.next());
                case "ack":
                    store.acknowledge(Long.parseLong(argument));
                    return response(new JSONObject().put("ok", true));
                case "send": return response(send(context, store, argument));
                default: throw new IllegalArgumentException("Unknown SMS bridge operation");
            }
        } catch (IllegalArgumentException | JSONException badRequest) {
            return response("{\"ok\":false}");
        } finally {
            Binder.restoreCallingIdentity(caller);
        }
    }

    private static JSONObject send(Context context, SmsStore store, String encoded) throws JSONException {
        if (encoded == null || encoded.length() > 12000) throw new IllegalArgumentException("Invalid message");
        JSONObject request = new JSONObject(new String(Base64.decode(encoded, BASE64), StandardCharsets.UTF_8));
        String id = request.getString("id");
        String number = request.getString("to");
        String body = request.getString("body");
        String transport = request.optString("transport", "sms");
        if (!LmsPdu.validId(id) || !number.matches("[+]?[0-9]{1,20}")
                || !("sms".equals(transport) || "lms".equals(transport))
                || body.isEmpty() || body.getBytes(StandardCharsets.UTF_8).length > 4000) {
            throw new IllegalArgumentException("Invalid message");
        }
        SmsManager manager = context.getSystemService(SmsManager.class);
        if ("lms".equals(transport)) {
            if (!store.reserve(id, number, 1, transport)) return new JSONObject().put("ok", true);
            try {
                Uri pdu = MmsFileProvider.stage(context, id, LmsPdu.compose(id, number, body));
                manager.sendMultimediaMessage(context, pdu, null, null, sentIntent(context, id, 0, true));
                return new JSONObject().put("ok", true);
            } catch (IOException | RuntimeException failure) {
                MmsFileProvider.remove(context, id);
                store.result(id, -1, 0);
                return new JSONObject().put("ok", false);
            }
        }
        ArrayList<String> parts = manager.divideMessage(body);
        if (!store.reserve(id, number, parts.size(), transport)) return new JSONObject().put("ok", true);

        ArrayList<PendingIntent> sent = new ArrayList<>(parts.size());
        for (int part = 0; part < parts.size(); part++) {
            sent.add(sentIntent(context, id, part, false));
        }
        try {
            if (parts.size() == 1) manager.sendTextMessage(number, null, parts.get(0), sent.get(0), null);
            else manager.sendMultipartTextMessage(number, null, parts, sent, null);
            return new JSONObject().put("ok", true);
        } catch (RuntimeException failure) {
            store.result(id, -1, 0);
            return new JSONObject().put("ok", false);
        }
    }

    private static PendingIntent sentIntent(Context context, String id, int part, boolean mms) {
        Intent result = new Intent(context, SentSms.class)
                .setData(Uri.parse("clawcall-sms://result/" + id + "/" + part))
                .putExtra("id", id).putExtra("part", part).putExtra("mms", mms);
        return PendingIntent.getBroadcast(context, 0, result, PendingIntent.FLAG_IMMUTABLE);
    }

    private static Bundle response(JSONObject object) { return response(object.toString()); }

    private static Bundle response(String json) {
        Bundle bundle = new Bundle();
        bundle.putString("payload", Base64.encodeToString(json.getBytes(StandardCharsets.UTF_8), BASE64));
        return bundle;
    }

    @Override public String getType(Uri uri) { return null; }
    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] arguments, String sortOrder) { throw new UnsupportedOperationException(); }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] arguments) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String selection, String[] arguments) { throw new UnsupportedOperationException(); }
}
