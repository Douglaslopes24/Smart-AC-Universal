package br.smartac.universal

/** Erro com código conhecido pelo núcleo: timeout, refused, auth, unsupported, protocol ou offline. */
class BridgeError(val code: String, message: String) : Exception(message)
