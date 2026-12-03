package dev.clawcall.usbsms;

import android.Manifest;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.SystemClock;
import android.telephony.TelephonyManager;

/** An ephemeral number for the current incoming call, available once to the USB gateway. */
public final class IncomingCaller extends BroadcastReceiver {
    private static String pendingNumber;
    private static long receivedAt;

    @Override
    @SuppressWarnings("deprecation") // Android's protected PHONE_STATE broadcast supplies the number.
    public void onReceive(Context context, Intent intent) {
        if (!TelephonyManager.ACTION_PHONE_STATE_CHANGED.equals(intent.getAction())) return;
        String state = intent.getStringExtra(TelephonyManager.EXTRA_STATE);
        synchronized (IncomingCaller.class) {
            if (!TelephonyManager.EXTRA_STATE_RINGING.equals(state)) {
                pendingNumber = null;
            } else if (intent.hasExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)) {
                String number = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER);
                pendingNumber = number != null && number.matches("[+]?[0-9]{1,20}") ? number : null;
                receivedAt = SystemClock.elapsedRealtime();
            }
        }
    }

    @SuppressWarnings("deprecation") // Confirm the broadcast's call is still ringing.
    static synchronized String takeNumber(Context context) {
        String number = pendingNumber;
        pendingNumber = null;
        if (number == null || SystemClock.elapsedRealtime() - receivedAt > 10_000
                || context.checkSelfPermission(Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED
                || context.checkSelfPermission(Manifest.permission.READ_CALL_LOG) != PackageManager.PERMISSION_GRANTED) {
            return "";
        }
        TelephonyManager phone = context.getSystemService(TelephonyManager.class);
        return phone != null && phone.getActiveModemCount() == 1
                && phone.getCallState() == TelephonyManager.CALL_STATE_RINGING ? number : "";
    }
}
