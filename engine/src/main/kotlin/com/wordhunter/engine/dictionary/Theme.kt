package com.wordhunter.engine.dictionary

/**
 * Temas do jogo. O [id] é estável: vai para o banco de dados, para as seeds e para o nome do
 * arquivo de palavras. Os rótulos na tela pertencem à interface, que os traduz.
 */
public enum class Theme(public val id: String) {
    ANIMALS("animais"),
    FRUITS("frutas"),
    COUNTRIES("paises"),
    CITIES("cidades"),
    TECHNOLOGY("tecnologia"),
    SPORTS("esportes"),
    MOVIES("filmes"),
    SERIES("series"),
    NATURE("natureza"),
    PROFESSIONS("profissoes"),
    FOOD("alimentos"),
    VEHICLES("veiculos"),
    HUMAN_BODY("corpo-humano"),
    HISTORY("historia"),
    SCIENCE("ciencia"),
    GAMES("jogos"),
    MUSIC("musica"),
    OBJECTS("objetos"),
    ;

    public companion object {
        public fun fromId(id: String): Theme? = entries.firstOrNull { it.id == id }
    }
}

/** O que o jogador escolheu: um conjunto de temas ou "Todos os Temas". */
public sealed interface ThemeSelection {
    public val themes: List<Theme>

    /** Identificador canônico, igual para a mesma escolha feita em qualquer ordem. */
    public val id: String

    public data object All : ThemeSelection {
        override val themes: List<Theme> = Theme.entries
        override val id: String = "todos"
    }

    public class Some(themes: Collection<Theme>) : ThemeSelection {
        override val themes: List<Theme> = themes.distinct().sortedBy { it.ordinal }
        override val id: String = this.themes.joinToString("+") { it.id }

        init {
            require(this.themes.isNotEmpty()) { "Escolha ao menos um tema" }
        }

        override fun equals(other: Any?): Boolean = other is Some && other.themes == themes
        override fun hashCode(): Int = themes.hashCode()
        override fun toString(): String = "Some($id)"
    }

    public companion object {
        public fun of(vararg themes: Theme): ThemeSelection = Some(themes.toList())

        /** Inverso de [id]; `null` se o texto não for uma seleção conhecida. */
        public fun fromId(id: String): ThemeSelection? {
            if (id == All.id) return All
            return Some(id.split('+').map { Theme.fromId(it) ?: return null })
        }
    }
}
