package com.ryane.plexplayer

import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import java.io.File

/**
 * Plays, likes and flags are written here first and then sent, so listening with no connection is not lost.
 * They go to the server in the order they happened. Plays carry a client id, so a resend is never counted twice.
 */
object Outbox {
    @Serializable
    data class Item(val method: String, val path: String, val body: String? = null)

    private const val MAX = 5000
    private var file: File? = null
    private val lock = Any()
    private val sending = Mutex()
    private val ser = ListSerializer(Item.serializer())

    fun init(dir: File) { file = File(dir, "outbox.json") }

    private fun read(): List<Item> = runCatching { Json.decodeFromString(ser, file!!.readText()) }.getOrDefault(emptyList())

    private fun write(items: List<Item>) {
        val f = file ?: return
        runCatching {
            val tmp = File(f.parentFile, f.name + ".tmp")
            tmp.writeText(Json.encodeToString(ser, items))
            tmp.renameTo(f)
        }
    }

    fun add(item: Item) = synchronized(lock) { write((read() + item).takeLast(MAX)) }

    fun size(): Int = synchronized(lock) { read().size }

    /** Sends what is waiting. Stops (and keeps the rest) as soon as the server cannot be reached. */
    suspend fun flush(api: Api) = sending.withLock {
        while (true) {
            val first = synchronized(lock) { read().firstOrNull() } ?: break
            val code = runCatching { api.send(first) }.getOrNull() ?: break
            // keep it for later when the server is struggling or the key is wrong; drop it if the server refuses the item itself
            if (code >= 500 || code == 401 || code == 403) break
            synchronized(lock) { write(read().drop(1)) }
        }
    }
}
