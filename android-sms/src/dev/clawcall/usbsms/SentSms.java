package dev.clawcall.usbsms;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class SentSms extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        String id = intent.getStringExtra("id");
        int part = intent.getIntExtra("part", -1);
        if (id != null && part >= 0) {
            int code = getResultCode();
            SmsStore.open(context).result(id, part, code == Activity.RESULT_OK ? 0 : (code == 0 ? -2 : code));
            if (intent.getBooleanExtra("mms", false)) MmsFileProvider.remove(context, id);
        }
    }
}
