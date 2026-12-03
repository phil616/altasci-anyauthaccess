package com.altasci.aaa.authenticator.ui

import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.altasci.aaa.authenticator.R
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import com.altasci.aaa.authenticator.data.EnrollmentTransfer
import com.altasci.aaa.authenticator.model.DEFAULT_SERVER_URL
import com.altasci.aaa.authenticator.model.EnrollmentForm
import com.altasci.aaa.authenticator.model.VerifiedRequest
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import java.io.ByteArrayOutputStream
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AuthenticatorApp(model: AuthViewModel = viewModel(factory = AuthViewModel.Factory)) {
    val device by model.device.collectAsStateWithLifecycle()
    val requests by model.requests.collectAsStateWithLifecycle()
    val busy by model.busy.collectAsStateWithLifecycle()
    val loading by model.loading.collectAsStateWithLifecycle()
    val activeOperation by model.activeOperation.collectAsStateWithLifecycle()
    val message by model.message.collectAsStateWithLifecycle()
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var selectedId by rememberSaveable { mutableStateOf<String?>(null) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis() / 1000) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(lifecycle, device?.id) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (isActive) {
                model.refresh()
                delay(5_000)
            }
        }
    }
    LaunchedEffect(Unit) {
        while (isActive) {
            now = System.currentTimeMillis() / 1000
            delay(1_000)
        }
    }
    val selected = requests.find { it.id == selectedId }
    LaunchedEffect(selectedId, selected?.id, busy, loading) {
        if (selectedId != null && selected == null && !busy && !loading) selectedId = null
    }
    BackHandler(selectedId != null) { selectedId = null }
    Scaffold(
        modifier = Modifier.imePadding(),
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            if (selectedId != null) "确认操作" else if (tab == 0) "认证" else "设置",
                            style = MaterialTheme.typography.titleLarge,
                        )
                        Text(
                            "AnyAuth",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                },
                colors =
                    TopAppBarDefaults.topAppBarColors(
                        containerColor = MaterialTheme.colorScheme.background
                    ),
                navigationIcon = {
                    if (selectedId != null)
                        IconButton(onClick = { selectedId = null }) {
                            AppIcon(AppSymbol.Back, "返回")
                        }
                    else
                        Surface(
                            modifier = Modifier.padding(start = 16.dp, end = 12.dp).size(38.dp),
                            shape = RoundedCornerShape(10.dp),
                            color = Color.White,
                        ) {
                            Image(
                                painterResource(R.drawable.ic_authenticator),
                                contentDescription = null,
                                modifier = Modifier.padding(2.dp),
                            )
                        }
                },
            )
        },
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                listOf("认证", "设置").forEachIndexed { index, title ->
                    NavigationBarItem(
                        selected = tab == index,
                        onClick = {
                            tab = index
                            selectedId = null
                        },
                        icon = {
                            BadgedBox(
                                badge = {
                                    if (index == 0 && requests.isNotEmpty())
                                        Badge { Text(requests.size.toString()) }
                                }
                            ) {
                                AppIcon(if (index == 0) AppSymbol.Shield else AppSymbol.Settings)
                            }
                        },
                        label = { Text(title) },
                    )
                }
            }
        },
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
            if (message.isNotBlank())
                Card(Modifier.fillMaxWidth().padding(16.dp)) {
                    Row(
                        Modifier.padding(12.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            message,
                            Modifier.weight(1f),
                            style = MaterialTheme.typography.bodySmall,
                        )
                        TextButton(onClick = model::clearMessage) { Text("关闭") }
                    }
                }
            if (busy || (loading && tab == 0)) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (busy)
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        activeOperation,
                        Modifier.weight(1f),
                        style = MaterialTheme.typography.bodySmall,
                    )
                    TextButton(onClick = model::cancelOperation) { Text("取消等待") }
                }
            when {
                tab == 1 ->
                    SettingsScreen(
                        device,
                        busy,
                        { tab = 0 },
                        model::rotate,
                        model::updateKeys,
                        model::clear,
                        { device?.let { model.health(it.serverUrl) } },
                        model::showMessage,
                    )
                device == null -> EnrollmentScreen(busy, model::enroll, model::health, model::clear)
                selected != null ->
                    RequestDetail(selected, now, busy) { model.decide(selected, it) }
                else ->
                    AuthenticationInbox(requests, now, busy || loading, model::refreshNow) {
                        selectedId = it
                    }
            }
        }
    }
}

@Composable
private fun EnrollmentScreen(
    busy: Boolean,
    enroll: (EnrollmentForm, String) -> Unit,
    health: (String) -> Unit,
    clear: () -> Unit,
) {
    var url by rememberSaveable {
        mutableStateOf(DEFAULT_SERVER_URL)
    }
    var issuer by rememberSaveable { mutableStateOf("anyauth") }
    var name by rememberSaveable { mutableStateOf("Android Authenticator") }
    var trustedKeys by rememberSaveable { mutableStateOf("") }
    var token by remember { mutableStateOf("") }
    var availableLevels by remember { mutableStateOf(listOf("confirm")) }
    var enabledLevels by rememberSaveable { mutableStateOf(listOf("confirm")) }
    val capabilityScope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                capabilityScope.launch {
                    val updated =
                        withContext(Dispatchers.IO) { SystemAuthentication.availableLevels() }
                    enabledLevels = enabledLevels.filter { it in updated }
                    availableLevels = updated
                }
            }
        }
        if (owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
            capabilityScope.launch {
                availableLevels =
                    withContext(Dispatchers.IO) { SystemAuthentication.availableLevels() }
            }
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    var imported by remember { mutableStateOf<EnrollmentTransfer?>(null) }
    var showManual by remember { mutableStateOf(false) }
    var confirmRecovery by remember { mutableStateOf(false) }
    var importMessage by remember { mutableStateOf("") }
    var showPaste by remember { mutableStateOf(false) }
    var pastedJson by remember { mutableStateOf("") }
    var importing by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val focusManager = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val coroutineScope = rememberCoroutineScope()
    fun importBinding(text: String) {
        imported = null
        token = ""
        try {
            val binding = EnrollmentTransfer.parse(text, name.trim())
            url = binding.form.serverUrl
            issuer = binding.form.issuer
            trustedKeys = binding.form.trustedKeys
            token = binding.token
            imported = binding
            showManual = false
            importMessage = "已读取绑定信息，请核对下方账户和服务地址后确认注册。"
            showPaste = false
            pastedJson = ""
        } catch (e: Exception) {
            importMessage = e.message?.take(240) ?: "绑定信息无法解析，请重新从 Web 生成"
        }
    }
    val scanner =
        rememberLauncherForActivityResult(ScanContract()) { result ->
            if (result.contents != null) importBinding(result.contents)
            else importMessage = "扫码已取消；请允许相机权限后重试，或导入绑定 JSON 文件。"
        }
    val filePicker =
        rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null)
                coroutineScope.launch {
                    importing = true
                    try {
                        val text =
                            withContext(Dispatchers.IO) {
                                context.contentResolver.openInputStream(uri)?.use { input ->
                                    val output = ByteArrayOutputStream()
                                    val buffer = ByteArray(4096)
                                    while (true) {
                                        val count = input.read(buffer)
                                        if (count < 0) break
                                        require(output.size() + count <= 32768) {
                                            "绑定 JSON 超过 32KB 限制"
                                        }
                                        output.write(buffer, 0, count)
                                    }
                                    output.toString("UTF-8")
                                } ?: error("无法读取所选文件")
                            }
                        importBinding(text)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        imported = null
                        token = ""
                        importMessage = e.message?.take(240) ?: "无法读取绑定 JSON 文件"
                    } finally {
                        importing = false
                    }
                }
        }
    var pendingAction by remember { mutableStateOf<(() -> Unit)?>(null) }
    var permissionMessage by remember { mutableStateOf("") }
    val permission = "android.permission.ACCESS_LOCAL_NETWORK"
    val launcher =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                if (pendingAction != null) pendingAction?.invoke()
                else permissionMessage = "权限已授予，请再次点击原按钮继续"
            } else permissionMessage = "未允许局域网连接，操作尚未发送。请在系统设置中授权后重试。"
            pendingAction = null
        }
    var privateNetwork by rememberSaveable { mutableStateOf(false) }
    fun withNetwork(action: () -> Unit) {
        val host = runCatching { java.net.URI(url.trim()).host }.getOrNull().orEmpty()
        val local =
            privateNetwork ||
                host == "localhost" ||
                host.startsWith("10.") ||
                host.startsWith("192.168.") ||
                host.endsWith(".local") ||
                host.split(".").let { parts ->
                    parts.size == 4 && parts[0] == "172" && (parts[1].toIntOrNull() ?: 0) in 16..31
                }
        if (
            local &&
                Build.VERSION.SDK_INT >= 37 &&
                ContextCompat.checkSelfPermission(context, permission) !=
                    PackageManager.PERMISSION_GRANTED
        ) {
            pendingAction = action
            launchPlatformAction(
                "局域网权限申请",
                {
                    permissionMessage = it
                    pendingAction = null
                },
            ) {
                launcher.launch(permission)
            }
        } else action()
    }
    LazyColumn(
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item { Text("注册认证设备", style = MaterialTheme.typography.headlineMedium) }
        item {
            Text(
                "在 AnyAuth Web 中生成设备绑定二维码，扫描后核对账户信息，即可连接认证服务。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        item {
            Button(
                onClick = {
                    focusManager.clearFocus()
                    keyboard?.hide()
                    launchPlatformAction("相机扫码", { importMessage = it }) {
                        scanner.launch(
                            ScanOptions()
                                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                                .setPrompt("扫描 AnyAuth Web 的设备注册二维码")
                                .setBeepEnabled(false)
                                .setBarcodeImageEnabled(false)
                                .setOrientationLocked(false)
                                .setCaptureActivity(
                                    com.altasci.aaa.authenticator.RegistrationScannerActivity::class
                                        .java
                                )
                        )
                    }
                },
                enabled = !busy && !importing,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("扫描 Web 注册二维码")
            }
            OutlinedButton(
                onClick = {
                    focusManager.clearFocus()
                    keyboard?.hide()
                    launchPlatformAction("文件选择器", { importMessage = it }) {
                        filePicker.launch(
                            arrayOf("application/json", "text/plain", "application/octet-stream")
                        )
                    }
                },
                enabled = !busy && !importing,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("导入绑定 JSON 文件")
            }
            TextButton(onClick = { showPaste = true }, enabled = !busy && !importing) {
                Text("粘贴绑定 JSON")
            }
        }
        if (importMessage.isNotBlank()) item { Text(importMessage) }
        imported?.let { binding ->
            item {
                Card(Modifier.fillMaxWidth()) {
                    Column(
                        Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text("核对注册信息", style = MaterialTheme.typography.titleMedium)
                        Text("账户：${binding.username.ifBlank { binding.form.subjectId.orEmpty() }}")
                        Text("服务地址：${binding.form.serverUrl}")
                        Text(
                            "主体：${binding.form.subjectId}",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        Text(
                            "有效期至：${Instant.ofEpochSecond(binding.expiresAt).atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("MM-dd HH:mm:ss"))}"
                        )
                    }
                }
            }
        }
        item {
            TextButton(onClick = { showManual = !showManual }, enabled = !busy) {
                Text(if (showManual) "收起手动配置" else "高级手动配置")
            }
        }
        if (showManual) {
            item {
                OutlinedTextField(
                    url,
                    {
                        url = it
                        imported = null
                    },
                    label = { Text("授权服务器地址") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    enabled = !busy,
                )
            }
            item {
                OutlinedTextField(
                    issuer,
                    {
                        issuer = it
                        imported = null
                    },
                    label = { Text("服务器 Issuer") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    enabled = !busy,
                )
            }
        }
        item {
            OutlinedTextField(
                name,
                { name = it },
                label = { Text("设备名称") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                enabled = !busy,
            )
        }
        if (showManual) {
            item {
                OutlinedTextField(
                    trustedKeys,
                    {
                        if (it.length <= 32768) {
                            trustedKeys = it
                            imported = null
                        }
                    },
                    label = { Text("可信公钥清单 JSON") },
                    modifier = Modifier.fillMaxWidth(),
                    minLines = 4,
                    maxLines = 8,
                    enabled = !busy,
                )
            }
            item {
                OutlinedTextField(
                    token,
                    {
                        token = it
                        imported = null
                    },
                    label = { Text("一次性注册令牌") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    enabled = !busy,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                )
            }
        }
        item {
            Text("登记认证等级", style = MaterialTheme.typography.titleMedium)
            Text(
                "确认级始终可用。启用密码级和生物级时，需要分别完成系统认证来登记独立密钥。",
                style = MaterialTheme.typography.bodySmall,
            )
            for (level in listOf("password", "bio")) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(
                        checked = level in enabledLevels,
                        enabled = !busy && level in availableLevels,
                        onCheckedChange = { selected ->
                            enabledLevels =
                                if (selected) (enabledLevels + level).distinct()
                                else enabledLevels - level
                        },
                    )
                    Text(
                        authLevelLabel(level) +
                            if (level !in availableLevels) " · 尚未在系统设置中启用" else ""
                    )
                }
            }
            TextButton(
                onClick = {
                    launchPlatformAction("系统安全设置", { importMessage = it }) {
                        context.startActivity(
                            android.content.Intent(
                                android.provider.Settings.ACTION_SECURITY_SETTINGS
                            )
                        )
                    }
                },
                enabled = !busy,
            ) {
                Text("打开系统安全设置")
            }
        }
        item {
            Button(
                onClick = {
                    withNetwork {
                        val binding = imported
                        if (
                            binding != null &&
                                binding.expiresAt <= System.currentTimeMillis() / 1000
                        ) {
                            importMessage = "绑定信息已过期，请在 Web 重新生成二维码"
                        } else {
                            enroll(
                                (binding?.form?.copy(name = name.trim())
                                        ?: EnrollmentForm(
                                            url.trim(),
                                            issuer.trim(),
                                            name.trim(),
                                            trustedKeys,
                                        ))
                                    .copy(enabledLevels = enabledLevels),
                                token.trim(),
                            )
                        }
                    }
                },
                enabled = !busy && !importing && token.isNotBlank() && trustedKeys.isNotBlank(),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(if (imported != null) "确认注册设备" else "注册设备")
            }
            TextButton(onClick = { withNetwork { health(url.trim()) } }, enabled = !busy) {
                Text("检查服务器连接")
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = privateNetwork, onCheckedChange = { privateNetwork = it })
                Text("连接企业内网（需要局域网权限）")
            }
        }
        if (permissionMessage.isNotBlank()) item { Text(permissionMessage) }
        item {
            Text(
                "系统密码和生物信息留在 Android 系统中，只向服务端提交密钥证明与操作签名。",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        if (showManual)
            item {
                TextButton(onClick = { confirmRecovery = true }, enabled = !busy) {
                    Text("清除无法解密的本机配置")
                }
            }
    }
    if (confirmRecovery)
        AlertDialog(
            onDismissRequest = { confirmRecovery = false },
            title = { Text("重置本机配置？") },
            text = { Text("将移除本机保存的密钥与登记配置。请确认已撤销旧设备，重置后需要重新绑定。") },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmRecovery = false
                        clear()
                    },
                    enabled = !busy,
                ) {
                    Text("确认重置")
                }
            },
            dismissButton = { TextButton(onClick = { confirmRecovery = false }) { Text("取消") } },
        )
    if (showPaste)
        AlertDialog(
            onDismissRequest = {
                showPaste = false
                pastedJson = ""
            },
            title = { Text("粘贴完整绑定 JSON") },
            text = {
                Column {
                    Text("复制 Web 下载文件的完整内容，无需分别填写服务器、公钥和令牌。")
                    OutlinedTextField(
                        pastedJson,
                        { if (it.toByteArray(Charsets.UTF_8).size <= 32768) pastedJson = it },
                        label = { Text("完整绑定 JSON") },
                        minLines = 4,
                        maxLines = 8,
                    )
                    if (importMessage.isNotBlank()) Text(importMessage)
                }
            },
            confirmButton = {
                TextButton(
                    onClick = { importBinding(pastedJson) },
                    enabled = pastedJson.isNotBlank(),
                ) {
                    Text("导入")
                }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        showPaste = false
                        pastedJson = ""
                    }
                ) {
                    Text("取消")
                }
            },
        )
}

@Composable
private fun RequestDetail(
    request: VerifiedRequest,
    now: Long,
    busy: Boolean,
    decide: (String) -> Unit,
) {
    var decision by remember(request.id) { mutableStateOf<String?>(null) }
    val enabled = !busy && now < request.expiresAt
    LazyColumn(
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            Text(request.title, style = MaterialTheme.typography.headlineMedium)
            StatusPill("来源已验证 · ${request.application}")
            Text(
                authLevelLabel(request.authLevel),
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.titleMedium,
            )
            if (request.authLevel != "confirm")
                Text("批准后将弹出系统认证，认证只授权这一次签名。拒绝无需系统认证。", style = MaterialTheme.typography.bodySmall)
        }
        item {
            Card(
                colors =
                    CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer
                    )
            ) {
                Column(Modifier.fillMaxWidth().padding(20.dp)) {
                    Text("操作匹配码")
                    Text(
                        request.bindingCode,
                        style = MaterialTheme.typography.displaySmall,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text("剩余 ${(request.expiresAt - now).coerceAtLeast(0)} 秒")
                }
            }
        }
        item {
            Card {
                Column(
                    Modifier.fillMaxWidth().padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    SettingValue("应用", request.application)
                    SettingValue("账户", request.subject)
                    SettingValue("操作", request.action)
                    if (request.description.isNotBlank()) SettingValue("说明", request.description)
                }
            }
        }
        item {
            Text("操作参数", style = MaterialTheme.typography.titleMedium)
            val values =
                remember(request.context) {
                    runCatching { org.json.JSONObject(request.context) }.getOrNull()
                }
            Card {
                Column(
                    Modifier.fillMaxWidth().padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    if (values == null) Text(request.context)
                    else if (values.length() == 0)
                        Text("此操作未附加额外参数", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    else
                        values.keys().asSequence().sorted().forEach { key ->
                            SettingValue(key, values.get(key).toString())
                        }
                }
            }
        }
        item {
            Text("批准将由本机密钥签名并提交，业务系统随后独立领取授权。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            Button(
                onClick = { decision = "approve" },
                enabled = enabled,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("批准此操作")
            }
            OutlinedButton(
                onClick = { decision = "deny" },
                enabled = enabled,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("拒绝此操作")
            }
        }
    }
    if (decision != null)
        AlertDialog(
            onDismissRequest = { decision = null },
            title = { Text(if (decision == "approve") "确认批准？" else "确认拒绝？") },
            text = { Text("${request.title}\n匹配码 ${request.bindingCode}\n请确认这是你预期的业务操作。") },
            confirmButton = {
                Button(
                    enabled = enabled,
                    onClick = {
                        decision?.let { selected ->
                            decision = null
                            decide(selected)
                        }
                    },
                ) {
                    Text(
                        if (decision == "approve" && request.authLevel != "confirm") "进行系统认证"
                        else "确认提交"
                    )
                }
            },
            dismissButton = { TextButton(onClick = { decision = null }) { Text("返回核对") } },
        )
}

private fun authLevelLabel(level: String): String =
    when (level) {
        "password" -> "密码级 · 系统锁屏 PIN／密码／图案"
        "bio" -> "生物级 · 系统强生物识别"
        else -> "确认级 · 核对后点击确认"
    }
