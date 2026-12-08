package com.gabriel.jarvis

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ToolExecutionPolicyTest {
    @Test fun readOnlyActionsDoNotRequireConfirmationFromEitherSource() {
        listOf("bateria", "hora", "data", "calcular", "status_codigo", "security_lab", "money_lab")
            .forEach { action ->
                assertFalse("$action should be read-only", ToolExecutionPolicy.requiresConfirmation(action, true))
                assertFalse("$action should be read-only", ToolExecutionPolicy.requiresConfirmation(action, false))
            }
    }

    @Test fun everyActionOutsideReadOnlyAllowlistRequiresConfirmation() {
        listOf(
            "mensagem", "ligar", "abrir_site", "lanterna", "volume", "alarme", "timer",
            "navegar", "configuracoes", "lembrar", "esquecer", "anotar", "ler_anotacoes",
            "apagar_anotacoes", "abrir_app", "pesquisar", "ler_tela", "tocar", "digitar",
            "gerar_codigo", "criar_projeto", "auditar_projeto", "listar_projetos",
            "organizar_downloads", "desfazer_organizacao", "trocar_voz", "personalidade",
            "lembrete", "tocar_musica", "continuar_codigo", "parar_codigo", "unknown"
        ).forEach { action ->
            assertTrue("$action from model must require confirmation", ToolExecutionPolicy.requiresConfirmation(action, true))
            assertTrue("$action direct must require confirmation", ToolExecutionPolicy.requiresConfirmation(action, false))
        }
    }

    @Test fun blankActionAlwaysRequiresConfirmation() {
        assertTrue(ToolExecutionPolicy.requiresConfirmation("  ", true))
        assertTrue(ToolExecutionPolicy.requiresConfirmation("", false))
    }

    @Test fun actionNamesAreNormalized() {
        assertFalse(ToolExecutionPolicy.requiresConfirmation(" HORA ", true))
        assertTrue(ToolExecutionPolicy.requiresConfirmation(" MENSAGEM ", false))
    }
}
