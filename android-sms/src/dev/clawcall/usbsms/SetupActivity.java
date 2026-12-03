package dev.clawcall.usbsms;

import android.Manifest;
import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;

public final class SetupActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Button grant = new Button(this);
        grant.setText("Allow SMS for the USB-connected Asterisk gateway");
        grant.setOnClickListener(view -> requestPermissions(new String[] {
                Manifest.permission.RECEIVE_SMS, Manifest.permission.SEND_SMS, Manifest.permission.READ_SMS }, 1));
        setContentView(grant);
    }
}
