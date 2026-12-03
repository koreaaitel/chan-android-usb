package dev.clawcall.usbsms;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.provider.Telephony;
import android.telephony.SmsMessage;
import java.util.UUID;

public final class IncomingSms extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(intent.getAction())) return;
        SmsMessage[] parts = Telephony.Sms.Intents.getMessagesFromIntent(intent);
        if (parts == null || parts.length == 0 || parts[0] == null) return;
        String address = parts[0].getOriginatingAddress();
        if (address == null || address.isEmpty()) return;
        StringBuilder body = new StringBuilder();
        for (SmsMessage part : parts) {
            if (part == null || !address.equals(part.getOriginatingAddress()) || part.getMessageBody() == null) return;
            body.append(part.getMessageBody());
        }
        SmsStore.open(context).incoming(UUID.randomUUID().toString(), address, body.toString(), parts.length);
    }
}
