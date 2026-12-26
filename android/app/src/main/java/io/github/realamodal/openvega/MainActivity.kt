package io.github.realamodal.openvega

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Text
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import kotlinx.coroutines.launch
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(SystemBarStyle.dark(Color.Transparent.toArgb()), SystemBarStyle.dark(Color.Transparent.toArgb()))
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        setContent {
            val look = Core.look.value
            val state = Core.state.value
            if (look != null && state != null) CompositionLocalProvider(LocalLook provides look) { Whole(state, ::open, ::copy) }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        Core.act("plugged")  // opened by plugging something in
    }

    private fun open(address: String) = startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)))
    private fun copy(text: String) = getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Bitcoin", text))
}

/** The bar at the top, the page, and the sidebar behind the menu button. */
@Composable
fun Whole(state: JSONObject, open: (String) -> Unit, copy: (String) -> Unit) {
    val look = LocalLook.current
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val stick = state.obj("stick")
    val where = state.getString("page") + (stick?.getLong("id") ?: "")
    var details by remember(where) { mutableStateOf(false) }
    val opened = remember(where) { Opened() }
    val close = { scope.launch { drawer.close() }; Unit }
    BackHandler(drawer.isOpen) { close() }
    BackHandler(details && !drawer.isOpen) { details = false }
    BackHandler(!details && !drawer.isOpen && state.getString("page") != "new") { Core.act("page", "new") }
    ModalNavigationDrawer(drawerState = drawer, drawerContent = {
        ModalDrawerSheet(Modifier.widthIn(max = 300.dp), drawerContainerColor = look.side, drawerShape = RoundedCornerShape(0.dp)) { Side(state, close, open, copy) }
    }) {
        Column(Modifier.fillMaxSize().background(look.page).imePadding()) {
            Row(Modifier.fillMaxWidth().background(look.side).statusBarsPadding().height(56.dp).padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Hit(clicked = { if (details) details = false else scope.launch { drawer.open() } }) { Icon(if (details) "back" else "menu", look.text) }
                Box(Modifier.weight(1f).padding(horizontal = 8.dp)) { if (stick != null) NameBox(stick) else Words("OpenVega", size = 18.sp, bold = true) }
                if (stick != null) Hit(clicked = { details = !details; if (details) Core.act("look_for_ways") }) { Icon("buttons", if (details || stick.getJSONObject("remote").getBoolean("usable")) look.text else look.soft) }
            }
            HorizontalDivider(color = look.line)
            Box(Modifier.weight(1f)) {
                key(where + details) {
                    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp).navigationBarsPadding(), horizontalAlignment = Alignment.CenterHorizontally) {
                        Column(Modifier.widthIn(max = 620.dp).fillMaxWidth()) {
                            state.obj("lost")?.let { Lost(it); Gap(12) }
                            when {
                                stick != null && details -> DetailsPage(stick)
                                stick != null -> StickPage(stick, opened)
                                else -> when (state.getString("page")) {
                                    "tools" -> state.arr("tools")?.let { ToolsPage(it, opened) }
                                    "help" -> state.arr("text")?.let { TextPage("Help", it, true) }
                                    "status" -> state.arr("text")?.let { TextPage("Project Status", it, false) }
                                    "settings" -> SettingsPage(state.getJSONObject("settings"))
                                    else -> state.obj("new")?.let { NewPage(it) }
                                }
                            }
                        }
                    }
                }
                state.obj("problem")?.let { Box(Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(12.dp).widthIn(max = 620.dp)) { ProblemCard(it, opened, look.red) } }
            }
        }
    }
    state.obj("question")?.let { Ask(it) }
    if (state.optString("need") == "password") Password()
    state.obj("report")?.let { Report(it) }
}

@Composable
private fun key(what: Any, content: @Composable () -> Unit) = androidx.compose.runtime.key(what) { content() }

/** The sidebar: each hotspot with its Fire Sticks, the ones seen before, then the pages. */
@Composable
private fun Side(state: JSONObject, close: () -> Unit, open: (String) -> Unit, copy: (String) -> Unit) = Column(Modifier.fillMaxHeight().safeDrawingPadding().padding(vertical = 6.dp)) {
    val look = LocalLook.current
    val page = state.getString("page")
    Entry("plus", "New", page == "new") { Core.act("page", "new"); close() }
    Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
        val board = state.getJSONObject("board")
        state.getJSONArray("groups").objects().forEach { group ->
            val sticks = group.getJSONArray("sticks").objects()
            if (group.getBoolean("board")) Board(board, 16.dp, sticks.isEmpty(), close)
            else {
            var menu by remember(group.getString("id")) { mutableStateOf(false) }
            val restarts = group.getJSONArray("restarts").texts()
            Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                val sign = group.getString("icon")
                if (sign.isNotEmpty()) Icon(sign, if (group.getBoolean("on")) look.green else look.amber, 16.dp, Modifier.padding(end = 0.dp))
                Column(Modifier.weight(1f).padding(start = if (sign.isEmpty()) 0.dp else 8.dp)) {
                    Words(group.getString("name"), if (sign.isEmpty()) look.soft else look.text, 14.sp, sign.isNotEmpty())
                    if (group.getString("line").isNotEmpty()) Words(group.getString("line"), look.soft, 12.sp)
                }
                if (restarts.isNotEmpty()) Box {
                    Hit(38.dp, { menu = true }) { Icon("dots", look.text, 16.dp) }
                    Menu(menu, { menu = false }, if (group.getBoolean("on")) restarts + "Stop hotspot" else listOf("Stop hotspot"), if (group.getBoolean("on")) "Restart hotspot" else null) {
                        if (it == "Stop hotspot") Core.act("stop", group.getString("id")) else Core.act("restart", group.getString("id"), it)
                    }
                }
            }
            }
            sticks.forEach { one ->
                val bare = look.picture(one.getString("model") + "/stick.png") == null
                val fore = if (one.getBoolean("online")) (if (bare) look.text else Color.White) else Color(0xffc9ccd1)
                Box(Modifier.padding(horizontal = 10.dp, vertical = 1.dp).fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(if (one.getBoolean("open")) look.picked else Color.Transparent)
                    .clickable { Core.act("open", one.getLong("id")); close() }.padding(6.dp)) {
                    Stick(one.getString("model"), 210)
                    Row(Modifier.align(Alignment.CenterStart).widthIn(max = 175.dp).padding(start = if (bare) 8.dp else 34.dp)) {
                        Words(one.getString("name"), fore, 14.sp, one.getBoolean("online"), Modifier.weight(1f), 1)
                        Words(one.getString("firmware"), Color(0xffc9ccd1), 12.sp)
                    }
                }
                if (one.getLong("id") == board.getLong("hanging")) Board(board, 44.dp, false, close)
            }
        }
    }
    HorizontalDivider(color = look.line)
    for ((name, icon, words) in listOf(Triple("tools", "cards", "Tools"), Triple("help", "help", "Help"), Triple("status", "status", "Project Status"))) Entry(icon, words, page == name) { Core.act("page", name); close() }
    val links = state.getJSONObject("links")
    Row {
        Box(Modifier.weight(1f)) { Entry("coffee", "Buy Me a Coffee", false, look.yellow) { open(links.getString("coffee")) } }
        Hit(clicked = { copy(links.getString("bitcoin")) }) { Icon("bitcoin", look.soft, 18.dp) }
    }
    Entry("settings", "Settings", page == "settings") { Core.act("page", "settings"); close() }
}

/** The ESP32-S3, and what a stick has of it: with the stick on its Ethernet, under the one it is only a keyboard for, or on its own. */
@Composable
private fun Board(board: JSONObject, start: Dp, alone: Boolean, close: () -> Unit) {
    val look = LocalLook.current
    var menu by remember { mutableStateOf(false) }
    val could = board.getJSONArray("could_be").objects()
    val on = board.getBoolean("on")
    val hotspot = (if (on) board.getJSONArray("restarts").texts() else listOf()) + if (board.getString("id").isNotEmpty()) listOf("Stop hotspot") else listOf()
    Row(Modifier.fillMaxWidth().clickable(could.isNotEmpty() || hotspot.isNotEmpty()) { menu = true }.padding(start = start, end = 10.dp, top = 10.dp, bottom = 6.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Row(Modifier.alpha(if (board.getBoolean("ready")) 1f else .4f).semantics { contentDescription = board.getString("name") }, verticalAlignment = Alignment.CenterVertically) {
            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) { repeat(2) { Box(Modifier.size(4.dp, 6.dp).background(look.chip("metal"))) } }
            Box(Modifier.size(54.dp, 21.dp).clip(RoundedCornerShape(3.dp)).background(look.chip("body")).padding(3.dp), Alignment.CenterEnd) {
                Box(Modifier.size(34.dp, 15.dp).clip(RoundedCornerShape(2.dp)).background(look.chip("metal")), Alignment.Center) { Text(board.getString("mark"), color = look.chip("ink"), fontSize = 10.sp, lineHeight = 11.sp, fontWeight = FontWeight.Bold) }
            }
        }
        board.getJSONArray("uses").texts().forEach { Solid(it, look.green) }
        Words(board.getString("line"), look.soft, 12.sp, modifier = Modifier.weight(1f))
        if (alone && could.isNotEmpty()) { Words("Choose", look.soft, 14.sp); Icon("open", look.soft, 14.dp) }
        else if (!alone && hotspot.isNotEmpty()) Icon("dots", look.text, 16.dp)
        Menu(menu, { menu = false }, could.map { it.getString("name") } + hotspot) { picked ->
            val stick = could.find { it.getString("name") == picked }
            if (stick != null) { Core.act("inside", stick.getLong("id")); close() }
            else if (picked == "Stop hotspot") Core.act("stop", board.getString("id")) else Core.act("restart", board.getString("id"), picked)
        }
    }
}

@Composable
private fun Entry(icon: String, words: String, on: Boolean, colour: Color? = null, clicked: () -> Unit) {
    val look = LocalLook.current
    Row(Modifier.fillMaxWidth().background(if (on) look.picked else Color.Transparent).clickable(onClick = clicked).padding(16.dp, 12.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Icon(icon, colour ?: look.soft, 18.dp)
        Words(words, colour ?: look.text)
    }
}

/** A stick stopped responding. */
@Composable
private fun Lost(lost: JSONObject) {
    val look = LocalLook.current
    Column(Modifier.fillMaxWidth().background(look.raised, RoundedCornerShape(8.dp)).border(1.dp, look.line, RoundedCornerShape(8.dp)).padding(14.dp), Arrangement.spacedBy(12.dp)) {
        Row { Icon("warning", look.amber); Words("**${lost.getString("name")}** stopped responding. What happened?", modifier = Modifier.weight(1f).padding(start = 10.dp)); Hit(28.dp, { Core.act("lost", "") }) { Icon("cross", look.soft, 16.dp) } }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) { lost.getJSONArray("words").texts().forEachIndexed { n, words -> Press(words) { Core.act("lost", lost.getJSONArray("answers").getString(n)) } } }
    }
}

@Composable
private fun Window(close: () -> Unit, content: @Composable () -> Unit) = Dialog(close) {
    val look = LocalLook.current
    Column(Modifier.fillMaxWidth().background(look.raised, RoundedCornerShape(14.dp)).border(1.dp, look.line, RoundedCornerShape(14.dp)).padding(18.dp), Arrangement.spacedBy(14.dp)) { content() }
}

@Composable
private fun Ask(question: JSONObject) = Window({ Core.act("answer", false) }) {
    Words(question.getString("text"))
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp, Alignment.End)) { Press("Cancel") { Core.act("answer", false) }; Press(question.getString("yes"), main = true) { Core.act("answer", true) } }
}

/** The root helper gives root over the network too, so it asks for a password. */
@Composable
private fun Password() = Window({ Core.act("password", null) }) {
    val look = LocalLook.current
    var words by remember { mutableStateOf("") }
    var again by remember { mutableStateOf("") }
    Words("Set a network password for the root helper.")
    for ((now, name, set) in listOf(Triple(words, "Password") { it: String -> words = it }, Triple(again, "Password again") { it: String -> again = it })) {
        BasicTextField(now, set, Modifier.fillMaxWidth().border(1.dp, look.edge, RoundedCornerShape(8.dp)).padding(12.dp), textStyle = TextStyle(look.text, 16.sp), singleLine = true, cursorBrush = SolidColor(look.text),
            visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), decorationBox = { inside -> Box { if (now.isEmpty()) Words(name, look.soft); inside() } })
    }
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp, Alignment.End)) { Press("No password") { Core.act("password", "") }; Press("Install", words.isNotEmpty() && words == again, true) { Core.act("password", words) } }
}

/** Report...: why it helps, then the report itself, exactly as it would be uploaded. Neither button is picked for you. */
@Composable
private fun Report(report: JSONObject) = Window({ Core.act("send_report", false) }) {
    val look = LocalLook.current
    Words(report.getString("ask"), size = 18.sp, bold = true)
    Words(report.getString("about"), size = 14.sp)
    Column { Words("Not included:", look.soft, 14.sp); Words("\u2022  Serial number", look.soft, 14.sp); Words("\u2022  IP address", look.soft, 14.sp) }
    Dark { SelectionContainer { Text(report.getString("text"), Modifier.verticalScroll(rememberScrollState()).horizontalScroll(rememberScrollState()), color = look.text, fontSize = 11.sp, fontFamily = FontFamily.Monospace, softWrap = false) } }
    Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.End) { Press("Upload anonymous report") { Core.act("send_report", true) }; Press("Don't upload") { Core.act("send_report", false) } }
}
