package ch.og.dictation.diagnostics

object NativeRoleProfiler {
    init { System.loadLibrary("sherpa-onnx-jni") }
    external fun start(enabled: Boolean): Boolean
    external fun clockNs(): Long
    external fun finish(path: String): Boolean
}
