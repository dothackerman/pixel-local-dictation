package ch.og.dictation.diagnostics

import java.util.UUID

class OpaqueId private constructor(private val value: String) {
    override fun toString() = value

    fun numbered(number: Int) = OpaqueId("$value:$number")

    companion object {
        fun random() = OpaqueId(UUID.randomUUID().toString())

        fun sha256(hex: String): OpaqueId {
            require(hex.matches(Regex("[a-f0-9]{64}"))) { "not a SHA-256" }
            return OpaqueId(hex)
        }
    }
}
