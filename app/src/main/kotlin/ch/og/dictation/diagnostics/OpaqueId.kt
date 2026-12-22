package ch.og.dictation.diagnostics

import java.util.UUID

class OpaqueId private constructor(private val value: String) {
    override fun toString() = value

    fun numbered(number: Int) = OpaqueId("$value:$number")

    companion object {
        fun random() = OpaqueId(UUID.randomUUID().toString())
    }
}
