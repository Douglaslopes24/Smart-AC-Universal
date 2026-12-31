package com.wordhunter.app

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.wordhunter.app.data.WordHunterDatabase
import com.wordhunter.app.session.Session
import com.wordhunter.app.session.SessionFactory
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.dictionary.LanguagePacks

fun memoryDatabase(): WordHunterDatabase =
    Room.inMemoryDatabaseBuilder(ApplicationProvider.getApplicationContext<Context>(), WordHunterDatabase::class.java)
        .allowMainThreadQueries()
        .build()

fun sessionFactory(): SessionFactory {
    var next = 0
    return SessionFactory(BoardGenerator(LanguagePacks.load())) { "partida-${++next}" }
}

/** Acha [count] palavras de verdade, traçando cada uma na grade. */
fun Session.find(count: Int = game.remainingWords.size, stepMs: Long = 1_000): Session {
    var state = game.resume()
    repeat(count) {
        val target = state.remainingWords.first()
        state = state.advance(stepMs).select(target.start, target.end).state
    }
    return copy(game = state)
}
