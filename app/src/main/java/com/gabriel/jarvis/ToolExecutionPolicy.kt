package com.gabriel.jarvis

import java.util.Locale

/**
 * Política conservadora de autorização.
 * Só consultas explicitamente classificadas como sem efeitos colaterais dispensam confirmação.
 * A lista é independente do Android para permitir reutilização pelo futuro adaptador desktop.
 */
internal object ToolExecutionPolicy {
    private val readOnlyActions = setOf(
        "bateria", "hora", "data", "calcular", "status_codigo", "security_lab", "money_lab"
    )

    fun requiresConfirmation(action: String, proposedByModel: Boolean): Boolean {
        val name = action.trim().lowercase(Locale.ROOT)
        if (name.isEmpty()) return true

        // Tanto comandos diretos quanto propostas do modelo passam pela mesma regra:
        // somente a allowlist de consultas sem efeitos colaterais é liberada.
        return name !in readOnlyActions
    }
}
