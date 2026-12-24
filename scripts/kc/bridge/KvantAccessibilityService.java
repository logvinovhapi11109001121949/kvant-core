/* KVANT W-340: сервис доступности для чтения UI-дерева (KvantBridge). */
package com.kvant.bridge;

import android.accessibilityservice.AccessibilityService;
import android.view.accessibility.AccessibilityEvent;

public class KvantAccessibilityService extends AccessibilityService {
    /** Текст последнего окна — читается мостом через op ui_dump. */
    public static volatile CharSequence lastWindowText = null;

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (event == null) return;
        CharSequence text = event.getText() == null ? null : event.getText().toString();
        if (text != null && !text.isEmpty()) lastWindowText = text;
        else {
            try {
                android.view.accessibility.AccessibilityNodeInfo n = getRootInActiveWindow();
                if (n != null) {
                    StringBuilder sb = new StringBuilder();
                    collect(n, sb, 0);
                    lastWindowText = sb.toString();
                    n.recycle();
                }
            } catch (Exception ignored) {}
        }
    }

    private void collect(android.view.accessibility.AccessibilityNodeInfo n, StringBuilder sb, int depth) {
        if (n == null || depth > 12) return;
        CharSequence c = n.getText();
        if (c != null && c.length() > 0) sb.append(c).append('\n');
        for (int i = 0; i < n.getChildCount(); i++) collect(n.getChild(i), sb, depth + 1);
    }

    @Override
    public void onInterrupt() { }
}
