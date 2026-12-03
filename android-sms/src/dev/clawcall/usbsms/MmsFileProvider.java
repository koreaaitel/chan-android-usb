package dev.clawcall.usbsms;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.nio.file.Files;

/** A single temporary send PDU, shared only by Android's MMS service URI grant. */
public final class MmsFileProvider extends ContentProvider {
    private static final String AUTHORITY = "dev.clawcall.usbsms.pdu";

    static Uri stage(Context context, String id, byte[] pdu) throws IOException {
        Files.write(file(context, id).toPath(), pdu);
        return new Uri.Builder().scheme("content").authority(AUTHORITY).appendPath(id).build();
    }

    static void remove(Context context, String id) {
        if (LmsPdu.validId(id)) {
            try {
                Files.deleteIfExists(file(context, id).toPath());
            } catch (IOException ignored) {
                // This lives in Android's application cache.
            }
        }
    }

    private static File file(Context context, String id) {
        if (!LmsPdu.validId(id)) throw new IllegalArgumentException("Invalid MMS request ID");
        return new File(context.getCacheDir(), "send-mms-" + id + ".pdu");
    }

    @Override public boolean onCreate() { return true; }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode) || !AUTHORITY.equals(uri.getAuthority()) || uri.getPathSegments().size() != 1
                || !LmsPdu.validId(uri.getLastPathSegment())) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(file(getContext(), uri.getLastPathSegment()), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public String getType(Uri uri) { return "application/vnd.wap.mms-message"; }
    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] arguments, String sortOrder) { throw new UnsupportedOperationException(); }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] arguments) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String selection, String[] arguments) { throw new UnsupportedOperationException(); }
}
