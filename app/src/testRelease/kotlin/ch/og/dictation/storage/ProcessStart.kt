package ch.og.dictation.storage

import org.robolectric.RuntimeEnvironment
import org.robolectric.shadows.ShadowApplication

internal fun startTheProcess() {
    val app = RuntimeEnvironment.getApplication()
    ShadowApplication.setProcessName(app.applicationInfo.processName)
    app.onCreate()
}
