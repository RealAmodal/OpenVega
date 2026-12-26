package io.github.realamodal.openvega

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONArray
import org.json.JSONObject

fun JSONArray.objects() = (0 until length()).map(::getJSONObject)
fun JSONArray.lists() = (0 until length()).map(::getJSONArray)
fun JSONArray.texts() = (0 until length()).map(::getString)
fun JSONObject.obj(name: String) = if (isNull(name)) null else optJSONObject(name)
fun JSONObject.arr(name: String) = if (isNull(name)) null else optJSONArray(name)

private val MARKS = Regex("""\*\*(.+?)\*\*|\[(.+?)]\((https?://[^)\s]+)\)""")

/** Words with **bold** and [links](https://...) in them. */
fun marked(words: String): AnnotatedString = buildAnnotatedString {
    var at = 0
    for (found in MARKS.findAll(words)) {
        append(words, at, found.range.first)
        val (bold, name, address) = found.destructured
        if (bold.isNotEmpty()) withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(bold) }
        else withLink(LinkAnnotation.Url(address, TextLinkStyles(SpanStyle(textDecoration = TextDecoration.Underline)))) { append(name) }
        at = found.range.last + 1
    }
    append(words, at, words.length)
}

@Composable
fun Words(words: String, colour: Color = LocalLook.current.text, size: TextUnit = 15.sp, bold: Boolean = false, modifier: Modifier = Modifier, lines: Int = Int.MAX_VALUE) =
    Text(marked(words), modifier, color = colour, fontSize = size, fontWeight = if (bold) FontWeight.SemiBold else FontWeight.Normal, lineHeight = size * 1.35, maxLines = lines, overflow = TextOverflow.Ellipsis)

/** A word to tap. */
@Composable
fun Under(words: String, clicked: () -> Unit) = Text(words, Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = clicked).padding(6.dp, 8.dp), color = LocalLook.current.text, fontSize = 15.sp, textDecoration = TextDecoration.Underline)

@Composable
fun Title(words: String, modifier: Modifier = Modifier) = Words(words, size = 21.sp, bold = true, modifier = modifier)

@Composable
fun Press(words: String, enabled: Boolean = true, main: Boolean = false, on: Boolean = false, shape: Shape = CircleShape, colour: Color? = null, clicked: () -> Unit) {
    val look = LocalLook.current
    val back = if (main) (if (enabled) look.text else Look.mix(look.page, look.text, .3f)) else if (on) look.picked else Color.Transparent
    val fore = colour ?: if (main) look.page else if (enabled) look.text else Look.mix(look.page, look.text, .38f)
    Box(
        Modifier.clip(shape).background(back).border(BorderStroke(1.dp, if (main) back else if (on) look.picked else if (enabled) look.edge else look.line), shape)
            .clickable(enabled, role = Role.Button, onClick = clicked).heightIn(min = 42.dp).padding(horizontal = if (main) 24.dp else 18.dp),
        Alignment.Center,
    ) { Words(words, fore, bold = main, lines = 1) }
}

/** One of a few, side by side. */
@Composable
fun <T> Ways(items: List<Pair<T, String>>, now: T?, colour: (T) -> Color? = { null }, picked: (T) -> Unit) = Row {
    items.forEachIndexed { k, (value, words) ->
        val left = if (k == 0) 8.dp else 0.dp
        val right = if (k == items.size - 1) 8.dp else 0.dp
        Press(words, on = value == now, shape = RoundedCornerShape(left, right, right, left), colour = colour(value).takeIf { value != now }) { picked(value) }
    }
}

/** A tool's icon in its circle. While it waits, a piece of ring goes around it. */
@Composable
fun Glyph(icon: String, waiting: Boolean = false, colour: Color = Color(0xffe6e6e6)) {
    val look = LocalLook.current
    val far = if (waiting) rememberInfiniteTransition(label = "ring").animateFloat(0f, 360f, infiniteRepeatable(tween(1800, easing = LinearEasing)), label = "ring").value else 0f
    Box(Modifier.size(44.dp).background(Look.mix(look.raised, look.text, .07f), CircleShape), Alignment.Center) {
        Icon(icon, colour, 24.dp)
        if (waiting) Canvas(Modifier.size(41.dp)) { drawArc(look.text, far, 90f, false, style = Stroke(2.dp.toPx(), cap = StrokeCap.Round)) }
    }
}

/** What was opened stays open while the page changes, and closes when you go to another one. */
class Opened { val all = mutableStateMapOf<String, Boolean>() }

/** Every tool and every problem is one of these: a sign, a name, a short line, then its controls. When there is more to read, a tap anywhere on it opens that. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Card(sign: @Composable () -> Unit, name: String, line: String, opened: Opened, id: String, more: (@Composable ColumnScope.() -> Unit)? = null, edge: Boolean = false,
         beside: (@Composable () -> Unit)? = null, under: (@Composable () -> Unit)? = null) {
    val look = LocalLook.current
    val shape = RoundedCornerShape(14.dp)
    val isOpen = opened.all[id] == true && more != null
    Column(
        Modifier.fillMaxWidth().clip(shape).background(look.raised).then(if (edge) Modifier.border(1.dp, look.line, shape) else Modifier)
            .then(if (more != null) Modifier.clickable { opened.all[id] = !isOpen } else Modifier).padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            sign()
            Column(Modifier.weight(1f).padding(start = 14.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Words(name, size = 16.sp, bold = true, modifier = Modifier.weight(1f, false))
                    if (more != null) Toggle(isOpen)
                }
                if (line.isNotEmpty()) Words(line, look.soft, 14.sp, modifier = Modifier.padding(top = 2.dp))
            }
            if (beside != null) Box(Modifier.padding(start = 12.dp)) { beside() }
        }
        if (under != null) FlowRow(Modifier.fillMaxWidth().padding(top = 14.dp), Arrangement.spacedBy(10.dp, Alignment.End), Arrangement.spacedBy(8.dp)) { under() }
        AnimatedVisibility(isOpen) {
            Column(Modifier.fillMaxWidth().padding(top = 14.dp).background(look.side, RoundedCornerShape(8.dp)).padding(14.dp)) { more?.invoke(this) }
        }
    }
}

/** An arrow on its own patch, right after the name. It turns over as the card opens. */
@Composable
fun Toggle(isOpen: Boolean) {
    val look = LocalLook.current
    val far by animateFloatAsState(if (isOpen) 180f else 0f, label = "toggle")
    Box(Modifier.padding(start = 10.dp).size(28.dp, 24.dp).background(look.patch, RoundedCornerShape(6.dp)), Alignment.Center) { Icon("open", look.text, 18.dp, Modifier.rotate(far)) }
}

/** A part of the Help page: [[sign, words]]. */
@Composable
fun Lines(lines: JSONArray) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    lines.lists().forEach { one ->
        Row {
            if (one.getString(0).isNotEmpty()) Words(one.getString(0), size = 14.sp, modifier = Modifier.width(22.dp))
            Words(one.getString(1), size = 14.sp)
        }
    }
}

@Composable
fun Flip(on: Boolean, enabled: Boolean = true, changed: (Boolean) -> Unit) {
    val look = LocalLook.current
    Switch(on, changed, enabled = enabled, colors = SwitchDefaults.colors(checkedTrackColor = look.green, checkedThumbColor = Color.White, uncheckedTrackColor = look.picked, uncheckedThumbColor = Color.White,
        uncheckedBorderColor = Color.Transparent, disabledCheckedTrackColor = look.green.copy(alpha = .45f), disabledUncheckedTrackColor = look.picked.copy(alpha = .45f), disabledUncheckedThumbColor = Color.White.copy(alpha = .5f)))
}

/** A list to pick from. */
@Composable
fun Pick(items: List<String>, now: Int, enabled: Boolean, picked: (Int) -> Unit) {
    val look = LocalLook.current
    var isOpen by remember { mutableStateOf(false) }
    Box {
        Row(Modifier.clip(RoundedCornerShape(8.dp)).border(1.dp, look.line, RoundedCornerShape(8.dp)).clickable(enabled) { isOpen = true }.heightIn(min = 42.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Words(items.getOrElse(now) { "" }, if (enabled) look.text else look.soft, lines = 1)
            Icon("open", look.soft, 18.dp, Modifier.padding(start = 6.dp))
        }
        Menu(isOpen, { isOpen = false }, items) { picked(items.indexOf(it)) }
    }
}

@Composable
fun Menu(isOpen: Boolean, close: () -> Unit, items: List<String>, heading: String? = null, picked: (String) -> Unit) {
    val look = LocalLook.current
    DropdownMenu(isOpen, close, containerColor = look.raised) {
        if (heading != null) Words(heading, look.soft, 13.sp, modifier = Modifier.padding(16.dp, 6.dp))
        items.forEach { DropdownMenuItem({ Words(it) }, { close(); picked(it) }) }
    }
}

/** One of the controls of a card. What it does goes back as it came: see openvega/core/cards.py. */
@Composable
fun Control(one: JSONObject) {
    val act = { value: Any? -> Core.act("control", one.getJSONArray("do").toString(), value?.let { if (it is String) JSONObject.quote(it) else it.toString() }) }
    when (one.getString("kind")) {
        "words" -> Words(one.getString("words"), LocalLook.current.soft, 14.sp)
        "switch" -> Flip(one.getBoolean("on"), one.getBoolean("enabled")) { act(it) }
        "choice" -> Pick(one.getJSONArray("items").texts(), one.getInt("now"), one.getBoolean("enabled")) { act(it) }
        "pair" -> Ways(one.getJSONArray("items").lists().map { it.getString(0) to it.getString(1) }, one.getString("now")) { act(it) }
        else -> Press(one.getString("words"), one.getBoolean("enabled"), one.getBoolean("main"), one.optBoolean("on")) { act(null) }
    }
}

@Composable
fun Hit(size: Dp = 44.dp, clicked: () -> Unit, inside: @Composable () -> Unit) = Box(Modifier.size(size).clip(CircleShape).clickable(onClick = clicked), Alignment.Center) { inside() }

@Composable
fun Line(content: @Composable RowScope.() -> Unit) = Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, content = content)
