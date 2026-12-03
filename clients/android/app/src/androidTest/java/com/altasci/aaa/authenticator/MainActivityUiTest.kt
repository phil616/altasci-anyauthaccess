package com.altasci.aaa.authenticator

import android.Manifest
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import org.junit.Rule
import org.junit.Test

/** Exercise the shipped Activity and its real launchers, not a replacement Compose host. */
class MainActivityUiTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    @Test
    fun protectionSettingIsAvailableBeforeDeviceEnrollmentAndDefaultsOff() {
        compose.onNodeWithText("设置", substring = false).performClick()
        compose.onNodeWithContentDescription("保护认证器").performScrollTo().assertIsOff()
    }

    private fun returnFromSystemPage() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        repeat(3) {
            instrumentation.uiAutomation.executeShellCommand("input keyevent 4").use {
                android.os.ParcelFileDescriptor.AutoCloseInputStream(it).readBytes()
            }
            repeat(25) {
                var returned = false
                instrumentation.runOnMainSync {
                    returned =
                        ActivityLifecycleMonitorRegistry.getInstance()
                            .getActivitiesInStage(Stage.RESUMED)
                            .any { it is MainActivity }
                }
                if (returned) return
                Thread.sleep(100)
            }
        }
        throw AssertionError("System page did not return to MainActivity")
    }

    @Test
    fun buttonsWorkAfterActivityRecreationAndInvalidImport() {
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("粘贴绑定 JSON"))
        compose.onNodeWithText("粘贴绑定 JSON").performClick()
        compose.onNodeWithText("完整绑定 JSON").performTextInput("not-json")
        compose.onNodeWithText("导入", substring = false).performClick()
        compose.onNodeWithText("取消", substring = false).performClick()
        compose.activityRule.scenario.recreate()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("粘贴绑定 JSON"))
        compose.onNodeWithText("粘贴绑定 JSON").performClick()
        compose.onNodeWithText("完整绑定 JSON").assertIsDisplayed()
        compose.onNodeWithText("取消", substring = false).performClick()
        compose.onNodeWithText("设置", substring = false).performClick()
        compose.onNodeWithText("认证", substring = false).performClick()
    }

    @Test
    fun scannerAndFilePickerReturnToUsableMainActivity() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.grantRuntimePermission(
            instrumentation.targetContext.packageName,
            Manifest.permission.CAMERA,
        )
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("扫描 Web 注册二维码"))
        compose.onNodeWithText("扫描 Web 注册二维码").performClick()
        Thread.sleep(1500)
        returnFromSystemPage()
        compose.onNodeWithText("导入绑定 JSON 文件").performScrollTo().performClick()
        Thread.sleep(1000)
        returnFromSystemPage()
        compose.onNodeWithText("粘贴绑定 JSON").performScrollTo().performClick()
        compose.onNodeWithText("完整绑定 JSON").assertIsDisplayed()
    }

    @Test
    fun diagnosticsExportLauncherReturnsWithoutLosingUi() {
        compose.onNodeWithText("设置", substring = false).performClick()
        compose.onNodeWithText("运行诊断", substring = false).performScrollTo().performClick()
        compose.onNodeWithText("本机运行诊断").assertIsDisplayed()
        compose.waitUntil(5000) {
            compose.onAllNodesWithText("导出", substring = false).fetchSemanticsNodes().any {
                !it.config.contains(androidx.compose.ui.semantics.SemanticsProperties.Disabled)
            }
        }
        compose.onNodeWithText("导出", substring = false).assertIsEnabled().performClick()
        Thread.sleep(1000)
        returnFromSystemPage()
        compose.onNodeWithText("复制并关闭").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("运行诊断"))
        compose.onNodeWithText("运行诊断", substring = false).assertIsDisplayed()
    }
}
