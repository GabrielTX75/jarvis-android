package com.gabriel.jarvis

import java.util.Locale

/**
 * Política pura de autorização para propostas de ferramentas.
 * Mantida sem dependências Android para permitir reutilização no futuro núcleo desktop.
 */
internal object ToolExecutionPolicy {
    private val modelSafeActions = setOf(
        "bateria", "hora", "data", "calcular", "status_codigo", "security_lab", "money_lab"
    )
    private val directSensitiveActions = setOf(
        "tocar", "digitar", "esquecer", "apagar_anotacoes",
        "organizar_downloads", "desfazer_organizacao"
    )

    fun requiresConfirmation(action: String, proposedByModel: Boolean): Boolean {
        val name = action.trim().lowercase(Locale.ROOT)
        if (name.isEmpty()) return true
        return if (proposedByModel) name !in modelSafeActions
        else name in directSensitiveActions
    }
}
