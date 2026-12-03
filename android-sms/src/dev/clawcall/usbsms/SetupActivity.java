package dev.clawcall.usbsms;

import android.Manifest;
import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;

public final class SetupActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Button grant = new Button(this);
        grant.setText("Allow SMS for the USB-connected Asterisk gateway");
        grant.setOnClickListener(view -> requestPermissions(new String[] {
                Manifest.permission.RECEIVE_SMS, Manifest.permission.SEND_SMS, Manifest.permission.READ_SMS }, 1));
        Button callerId = new Button(this);
        callerId.setText("Allow incoming caller ID for the USB gateway");
        callerId.setOnClickListener(view -> requestPermissions(new String[] {
                Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_CALL_LOG }, 2));
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.addView(grant);
        layout.addView(callerId);
        setContentView(layout);
    }
}
