package com.gabriel.jarvis

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ToolExecutionPolicyTest {
    @Test fun modelCanRunOnlyReadOnlyLowRiskActionsWithoutConfirmation() {
        listOf("bateria", "hora", "data", "calcular", "status_codigo", "security_lab", "money_lab")
            .forEach { assertFalse("$it should be low risk", ToolExecutionPolicy.requiresConfirmation(it, true)) }
    }

    @Test fun modelProposalsForSideEffectsRequireConfirmation() {
        listOf("mensagem", "ligar", "abrir_site", "lanterna", "lembrar", "anotar", "abrir_app", "unknown")
            .forEach { assertTrue("$it should require confirmation", ToolExecutionPolicy.requiresConfirmation(it, true)) }
    }

    @Test fun directSensitiveActionsRequireConfirmation() {
        listOf("tocar", "digitar", "esquecer", "apagar_anotacoes", "organizar_downloads", "desfazer_organizacao")
            .forEach { assertTrue("$it should require confirmation", ToolExecutionPolicy.requiresConfirmation(it, false)) }
    }

    @Test fun directOrdinaryCommandsKeepExistingBehavior() {
        listOf("bateria", "hora", "lanterna", "volume", "mensagem")
            .forEach { assertFalse("$it should keep direct-command behavior", ToolExecutionPolicy.requiresConfirmation(it, false)) }
    }

    @Test fun blankActionAlwaysRequiresConfirmation() {
        assertTrue(ToolExecutionPolicy.requiresConfirmation("  ", true))
        assertTrue(ToolExecutionPolicy.requiresConfirmation("", false))
    }
}
