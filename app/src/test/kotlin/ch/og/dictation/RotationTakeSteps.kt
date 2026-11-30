package ch.og.dictation

import ch.og.dictation.take.ROTATION_HOLD_GAP_MS
import ch.og.dictation.take.ROTATION_SETTLE_MS
import android.view.Surface

private typealias TakeStep = (String, TakeBench.() -> Unit) -> Unit

/** The actions shared by the panel and trace goldens. Each suite observes its own output. */
internal fun rotateWhileRecordingSteps(step: TakeStep, released: () -> Unit) {
    step("open on a text field") { open() }
    step("speech") { speak() }
    step("rotate to landscape") { rotate(Surface.ROTATION_90) }
    step("rotation settled") { advance(ROTATION_HOLD_GAP_MS * 2) }
    step("more speech") { speak(second = true) }
    step("rotate back to portrait") { rotate(Surface.ROTATION_0) }
    step("rotation settled") { advance(ROTATION_HOLD_GAP_MS * 2) }
    step("Stop") { press(R.id.microphone) }
    released()
    step("text prepared") { finish() }
}

internal fun stopThenRotateSteps(step: TakeStep, released: () -> Unit) {
    step("open on a text field") { open() }
    step("speech") { speak() }
    step("Stop") { press(R.id.microphone) }
    step("rotate to landscape") { rotate(Surface.ROTATION_90) }
    released()
    step("text prepared") { finish() }
    step("rotation settled") { advance(ROTATION_SETTLE_MS); finish() }
}
