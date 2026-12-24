// W-342: thin entry point to start/stop the overlay service (voice/motion trigger).
package com.kvant.overlay;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

public class OverlayControlActivity extends Activity {
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        String a = getIntent() == null ? null : getIntent().getAction();
        if ("com.kvant.overlay.STOP".equals(a)) stopService(new Intent(this, KvantOverlayService.class));
        else startService(new Intent(this, KvantOverlayService.class));
        finish();
    }
}
