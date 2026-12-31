package com.wordhunter.engine.dictionary

/**
 * Pacote de um idioma: palavras por tema, letras usadas para preencher a grade e sequências
 * que nunca podem aparecer por acaso no preenchimento.
 *
 * Para acrescentar um idioma, crie `dictionary/<idioma>/` com os mesmos arquivos do pt-BR.
 */
public class LanguagePack(
    public val languageTag: String,
    private val wordsByTheme: Map<Theme, List<Word>>,
    /** Cada letra aparece tantas vezes quanto o seu peso no idioma. */
    public val fillerLetters: String,
    public val blockedSequences: List<String>,
) {
    init {
        require(fillerLetters.isNotEmpty() && fillerLetters.all { it in 'A'..'Z' })
        require(blockedSequences.all { s -> s.length >= 3 && s.all { it in 'A'..'Z' } })
    }

    public fun words(theme: Theme): List<Word> = wordsByTheme[theme].orEmpty()

    /**
     * Palavras da seleção sem repetição e em ordem canônica. A ordem importa: ela alimenta o
     * sorteio, então não pode depender da ordem das linhas no arquivo.
     */
    public fun words(selection: ThemeSelection): List<Word> =
        selection.themes.flatMap(::words).distinctBy { it.letters }.sortedBy { it.letters }
}

public object LanguagePacks {
    public const val DEFAULT: String = "pt-BR"

    private val cache = java.util.concurrent.ConcurrentHashMap<String, LanguagePack>()

    /** Lê o pacote embutido no aplicativo; as leituras seguintes vêm da memória. */
    public fun load(languageTag: String = DEFAULT): LanguagePack =
        cache.getOrPut(languageTag) { read(languageTag) }

    private fun read(tag: String): LanguagePack {
        val words = Theme.entries.associateWith { theme ->
            lines("$tag/${theme.id}.txt")
                .flatMap { it.split(',') }.filter { it.isNotBlank() }.map(Word::of)
        }
        val filler = lines("$tag/_letras.txt").joinToString("") { line ->
            val (letter, weight) = line.split(Regex("\\s+"), limit = 2)
            letter.repeat(weight.toInt())
        }
        return LanguagePack(tag, words, filler, lines("$tag/_bloqueadas.txt"))
    }

    private fun lines(path: String): List<String> {
        val stream = LanguagePacks::class.java.getResourceAsStream("/dictionary/$path")
            ?: throw IllegalArgumentException("Dicionário não encontrado: $path")
        return stream.bufferedReader(Charsets.UTF_8).useLines { all ->
            all.map { it.substringBefore('#').trim() }.filter { it.isNotEmpty() }.toList()
        }
    }
}
