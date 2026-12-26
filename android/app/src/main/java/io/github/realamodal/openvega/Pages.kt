package io.github.realamodal.openvega

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.painter.BitmapPainter
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONArray
import org.json.JSONObject

/** A Fire Stick's page. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun StickPage(stick: JSONObject, opened: Opened) = Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
    val look = LocalLook.current
    if (stick.getString("model").isNotEmpty()) Title("Available tools", Modifier.padding(top = 4.dp, bottom = 2.dp))
    stick.getJSONArray("cards").objects().forEach { one ->
        when (one.getString("kind")) {
            "note" -> if (one.getString("look") == "ask") Box(Modifier.fillMaxWidth().background(look.raised, RoundedCornerShape(8.dp)).border(1.dp, look.line, RoundedCornerShape(8.dp)).padding(12.dp)) { Words(one.getString("text"), size = 14.sp) }
                else Words(one.getString("text"), look.soft)
            "problem" -> ProblemCard(one, opened, if (one.getString("colour") == "amber") look.amber else look.red)
            "patches" -> Patches(one)
            "all" -> Row(Modifier.padding(top = 10.dp).clickable { Core.act("control", one.getJSONArray("do").toString(), (!one.getBoolean("open")).toString()) }, verticalAlignment = Alignment.CenterVertically) { Title(one.getString("text")); Toggle(one.getBoolean("open")) }
            else -> {
                val controls = one.getJSONArray("controls").objects()
                val small = controls.size == 1 && controls[0].getString("kind") == "switch"
                val help = one.getJSONArray("help")
                Card({ Glyph(one.getString("icon"), one.getBoolean("waiting")) }, one.getString("name"), one.getString("line"), opened, one.getString("id"), if (help.length() > 0) ({ Lines(help) }) else null,
                    beside = if (small) ({ Control(controls[0]) }) else null, under = if (small || controls.isEmpty()) null else ({ controls.forEach { Control(it) } }))
            }
        }
    }
    Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) { Title("History", Modifier.weight(1f)) }
    stick.getJSONArray("history").lists().forEachIndexed { n, one ->
        Row {
            Words(one.getString(0), look.soft, 14.sp, modifier = Modifier.widthIn(min = 56.dp).padding(end = 12.dp))
            Words(one.getString(1), if (n == 0) look.text else look.soft, 14.sp)
        }
    }
    FlowRow(Modifier.padding(top = 6.dp), Arrangement.spacedBy(10.dp), Arrangement.spacedBy(8.dp)) {
        Press("Mark as factory reset") { Core.act("reset") }
        Press("Delete") { Core.act("delete") }
    }
}

@Composable
fun ProblemCard(one: JSONObject, opened: Opened, colour: Color) {
    val help = one.getJSONArray("help")
    val report = one.getString("report")
    Card({ Box(Modifier.size(44.dp), Alignment.Center) { Icon("warning", colour, 26.dp) } }, one.getString("name"), one.getString("line"), opened, one.optString("id", "problem"),
        if (help.length() > 0) ({ Lines(help) }) else null, edge = true,
        beside = if (report.isEmpty()) null else ({ Under("Report\u2026") { Core.act("report", report) } }))
}

/** What Custom lists under Root. */
@Composable
private fun Patches(one: JSONObject) = Column(Modifier.padding(start = 6.dp, end = 4.dp)) {
    val look = LocalLook.current
    one.getJSONArray("rows").objects().forEach { row ->
        Line {
            if (row.isNull("pick")) Words(row.getString("name"), modifier = Modifier.weight(1f).padding(12.dp, 10.dp))
            else {
                Checkbox(row.getBoolean("pick"), { Core.act("control", row.getJSONArray("do").toString(), it.toString()) }, enabled = row.getBoolean("enabled"),
                    colors = CheckboxDefaults.colors(checkedColor = look.text, checkmarkColor = look.page, uncheckedColor = look.soft))
                Words(row.getString("name"), modifier = Modifier.weight(1f))
            }
            row.getJSONArray("controls").objects().forEach { Box(Modifier.padding(start = 8.dp)) { Control(it) } }
        }
    }
}

/** New: connect a Fire Stick. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun NewPage(page: JSONObject) = Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
    val look = LocalLook.current
    Title("Connect your Fire Stick", Modifier.padding(top = 4.dp))
    val ways = page.getJSONArray("ways").lists()
    if (ways.isNotEmpty()) Ways(ways.map { it.getString(0) to it.getString(1) }, ways.find { it.getBoolean(2) }?.getString(0)) { Core.act("adapter", it) }
    page.getJSONArray("lines").lists().forEach { one ->
        Column {
            Words(one.getString(0), look.soft)
            if (one.getString(1).isNotEmpty()) Words(one.getString(1), size = 19.sp, bold = true)
        }
    }
    page.arr("button")?.let { Press(it.getString(0), main = true) { Core.act("connect") } }
    page.getJSONArray("sticks").objects().forEach { one ->
        Line {
            Stick(one.getString("model"), 120)
            Words(one.getString("name"), modifier = Modifier.weight(1f).padding(horizontal = 12.dp))
            if (one.getString("model").isEmpty()) Words(one.getString("line"), look.soft) else Press("Open") { Core.act("open", one.getLong("id")) }
        }
    }
    if (page.getString("waiting").isNotEmpty()) Words(page.getString("waiting"), look.soft)
}

/** The picture of a model. */
@Composable
fun Stick(model: String, wide: Int) {
    val picture = LocalLook.current.picture("$model/stick.png") ?: return
    Image(BitmapPainter(picture), null, Modifier.width(wide.dp), contentScale = ContentScale.FillWidth)
}

/** Every tool there is, without a Fire Stick. */
@Composable
fun ToolsPage(tools: JSONArray, opened: Opened) = Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
    val look = LocalLook.current
    Title("Tools", Modifier.padding(top = 4.dp, bottom = 2.dp))
    tools.objects().forEach { tool ->
        val first = tool.getJSONArray("first")
        val rows = tool.getJSONArray("rows").lists()
        val rest = tool.getJSONArray("rest")
        val more = first.length() + rows.size + rest.length() > 0
        Card({ Glyph(tool.getString("icon")) }, tool.getString("name"), "", opened, tool.getString("id"), if (!more) null else ({
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (first.length() > 0) Lines(first)
                if (rows.isNotEmpty()) Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    rows.forEach { Row { Words(it.getString(0), look.soft, 14.sp, modifier = Modifier.width(100.dp)); Words(it.getString(1), size = 14.sp) } }
                }
                if (rest.length() > 0) Lines(rest)
            }
        }))
    }
}

/** Help and Project Status: [[kind, words]], see openvega/core/bridge.py, written(). */
@Composable
fun TextPage(title: String, text: JSONArray, warn: Boolean) = Column {
    val look = LocalLook.current
    Title(title, Modifier.padding(top = 4.dp, bottom = 10.dp))
    text.lists().forEachIndexed { n, one ->
        val (kind, words) = one.getString(0) to one.getString(1)
        when {
            kind in listOf("1", "2", "3", "4") -> Words(words, if (warn && n == 0) look.amber else look.text, if (kind > "2") 17.sp else 19.sp, true, Modifier.padding(top = if (n == 0) 0.dp else 18.dp, bottom = 6.dp))
            kind.isEmpty() -> Words(words, modifier = Modifier.padding(bottom = 8.dp))
            else -> Row(Modifier.padding(bottom = 5.dp)) { Words(kind, modifier = Modifier.width(24.dp)); Words(words) }
        }
    }
}

@Composable
fun SettingsPage(settings: JSONObject) = Column {
    val look = LocalLook.current
    Title("Settings", Modifier.padding(top = 4.dp, bottom = 6.dp))
    for ((name, words) in listOf("show_firmware" to "Display firmware version next to name in sidebar", "share" to "Anonymous telemetry")) {
        Line {
            Words(words, modifier = Modifier.weight(1f).padding(vertical = 12.dp).padding(end = 12.dp))
            Flip(settings.getBoolean(name)) { Core.act("setting", name, it) }
        }
    }
    Title("Errors", Modifier.padding(top = 20.dp, bottom = 6.dp))
    val errors = settings.getJSONArray("errors").lists()
    if (errors.isEmpty()) Words("No errors.", look.soft)
    errors.forEach { Column(Modifier.padding(vertical = 6.dp)) { Words(it.getString(0)); Words(it.getString(1), look.soft, 13.sp) } }
}

/** What the window has on its right: what is known about the stick, and its remote. */
@Composable
fun DetailsPage(stick: JSONObject) = Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
    val look = LocalLook.current
    var shown by remember(stick.getLong("id")) { mutableStateOf(false) }
    Title("Overview", Modifier.padding(top = 4.dp, bottom = 2.dp))
    val serial = stick.getJSONArray("serial").lists()
    (stick.getJSONArray("facts").lists() + if (shown) serial else emptyList()).forEach { one -> Fact(one.getString(0), one.getString(1), one.getString(2) == "Assumed") }
    if (serial.isNotEmpty()) Row(Modifier.clickable { shown = !shown }.padding(vertical = 2.dp)) { if (shown) Words("Hide", look.soft) else Fact("Serial", "Hidden", true) }
    Title("Remote", Modifier.padding(top = 18.dp, bottom = 2.dp))
    Remote(stick.getJSONObject("remote"))
}

@Composable
private fun Fact(name: String, value: String, soft: Boolean) = Row {
    val look = LocalLook.current
    Words(name, look.soft, modifier = Modifier.width(130.dp))
    Words(value, if (soft) look.soft else look.text)
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Remote(remote: JSONObject) {
    val look = LocalLook.current
    val ways = remote.getJSONArray("ways").texts()
    val way = remote.getString("way")
    val keys = remote.getJSONArray("keys").texts().toSet()
    if (ways.isNotEmpty()) Ways(ways.map { it to it }, way, { look.way(it) }) { Core.act("way", it) }
    val said = remote.getString("said")
    if (said.isNotEmpty()) Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) { Words(said, look.soft); if (remote.getBoolean("pair")) Box(Modifier.padding(start = 8.dp)) { Under("Pair") { Core.act("pair") } } }
    val picture: ImageBitmap = look.picture("remote.png") ?: return
    val about = look.remote
    val wide = about.getInt("wide"); val top = about.getInt("top"); val high = about.getInt("high")
    val sending = remote.getString("sending")
    Box(Modifier.fillMaxWidth().padding(top = 10.dp), Alignment.TopCenter) {
        val scale = picture.width / wide.toFloat()
        val painter = BitmapPainter(picture, IntOffset(0, (top * scale).toInt()), IntSize(picture.width, (high * scale).toInt().coerceAtMost(picture.height - (top * scale).toInt())))
        Image(painter, "Remote", Modifier.widthIn(max = 236.dp).fillMaxWidth(.62f).aspectRatio(wide / high.toFloat()).clip(RoundedCornerShape(28.dp))
            .pointerInput(keys) {
                detectTapGestures { at ->
                    val key = Core.under(at.x / size.width * wide, at.y / size.width * wide + top)
                    if (key in keys) Core.act("press", key)
                }
            }
            .drawWithContent {
                drawContent()
                val part = size.width / wide
                if (keys.isEmpty()) drawRoundRect(look.page.copy(alpha = .62f), Offset.Zero, Size(size.width, size.height), CornerRadius(40f))
                about.getJSONObject("buttons").optJSONArray(sending)?.let { one ->
                    if (one.getString(1) == "circle") drawCircle(look.green.copy(alpha = .55f), one.getInt(4) * part, Offset(one.getInt(2) * part, (one.getInt(3) - top) * part))
                }
            }, contentScale = ContentScale.FillBounds)
    }
    val combos = remote.getJSONArray("combos").objects()
    if (combos.isNotEmpty()) FlowRow(Modifier.padding(top = 12.dp), Arrangement.spacedBy(8.dp), Arrangement.spacedBy(8.dp)) {
        combos.forEach { one -> Press(one.getString("name"), on = sending == one.getString("name"), colour = if (one.getString("ask").isNotEmpty()) Color(0xffff7b83) else null) { Core.act("combo", one.getString("name")) } }
    }
}

/** The stick's name, to tap and change. Until it has one, its letter is its name. */
@Composable
fun NameBox(stick: JSONObject) {
    val look = LocalLook.current
    val focus = LocalFocusManager.current
    val now = stick.getString("name")
    var words by remember(stick.getLong("id"), now) { mutableStateOf(now) }
    var typing by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        BasicTextField(words, { words = it }, Modifier.weight(1f, false).width(IntrinsicSize.Min).widthIn(min = 24.dp).onFocusChanged { if (typing && !it.isFocused) Core.act("rename", words); typing = it.isFocused },
            textStyle = TextStyle(look.text, 20.sp, FontWeight.SemiBold), singleLine = true, cursorBrush = SolidColor(look.text),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done), keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }),
            decorationBox = { inside -> Box { if (words.isEmpty() && !typing) Words(stick.getString("title"), size = 20.sp, bold = true, lines = 1); inside() } })
        if (!typing) Icon("pencil", look.picked, 18.dp, Modifier.padding(start = 8.dp))
    }
}

@Composable
fun Gap(high: Int) = Spacer(Modifier.height(high.dp))

@Composable
fun Dark(content: @Composable () -> Unit) = Box(Modifier.heightIn(max = 320.dp).clip(RoundedCornerShape(8.dp)).background(LocalLook.current.side).padding(12.dp)) { content() }
