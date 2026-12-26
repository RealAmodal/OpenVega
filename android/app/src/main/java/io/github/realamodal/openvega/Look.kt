package io.github.realamodal.openvega

import android.graphics.BitmapFactory
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** The colours, icons and pictures, which are the window's: openvega/core/look.py. */
class Look(about: JSONObject) {
    private val colours = about.getJSONObject("colours")
    private val icons = about.getJSONObject("icons")
    private val ways = about.getJSONObject("ways")
    private val data = about.getString("data")
    val remote: JSONObject = about.getJSONObject("remote")
    private val pictures = HashMap<String, ImageBitmap?>()

    private fun colour(name: String) = Color(android.graphics.Color.parseColor(colours.getString(name)))
    val page = colour("page"); val side = colour("side"); val raised = colour("raised"); val picked = colour("picked")
    val text = colour("text"); val soft = colour("soft"); val line = colour("line")
    val green = colour("green"); val amber = colour("amber"); val red = colour("red"); val yellow = colour("yellow")
    val edge = mix(page, text, .22f)
    val patch = mix(page, text, .18f)

    fun way(name: String) = Color(android.graphics.Color.parseColor(ways.optString(name, "#a0a0a0")))
    fun icon(name: String): JSONArray? = icons.optJSONArray(name)
    private val solids = about.getJSONObject("solid")
    fun solid(name: String): JSONArray? = solids.optJSONArray(name)
    private val chips = about.getJSONObject("chip")
    fun chip(part: String) = Color(android.graphics.Color.parseColor(chips.getString(part)))
    fun picture(name: String) = pictures.getOrPut(name) { File(data, name).takeIf { it.isFile }?.let { BitmapFactory.decodeFile(it.path)?.asImageBitmap() } }

    companion object {
        fun mix(a: Color, b: Color, part: Float) = Color(a.red + (b.red - a.red) * part, a.green + (b.green - a.green) * part, a.blue + (b.blue - a.blue) * part)
    }
}

val LocalLook = staticCompositionLocalOf<Look> { error("no look") }

/** One of the icons, drawn from the same lines as in the window. */
@Composable
fun Icon(name: String, colour: Color = LocalLook.current.soft, size: Dp = 22.dp, modifier: Modifier = Modifier) {
    val parts = LocalLook.current.icon(name) ?: return
    Canvas(modifier.size(size)) {
        scale(this.size.width / 24f, Offset.Zero) {
            val pen = Stroke(1.9f, cap = StrokeCap.Round, join = StrokeJoin.Round)
            for (k in 0 until parts.length()) {
                val part = parts.getJSONArray(k)
                fun n(at: Int) = part.getDouble(at + 1).toFloat()
                when (part.getString(0)) {
                    "L" -> drawPath(Path().apply { moveTo(n(0), n(1)); for (p in 2 until part.length() - 1 step 2) lineTo(n(p), n(p + 1)) }, colour, style = pen)
                    "A" -> drawArc(colour, -n(4), -n(5), false, Offset(n(0), n(1)), Size(n(2), n(3)), style = pen)
                    "R" -> drawRoundRect(colour, Offset(n(0), n(1)), Size(n(2), n(3)), CornerRadius(n(4)), pen)
                    "C" -> drawCircle(colour, n(2), Offset(n(0), n(1)), style = pen)
                    "F" -> drawCircle(colour, n(2), Offset(n(0), n(1)))
                }
            }
        }
    }
}

/** What a stick has of the ESP32-S3: its keyboard or its Ethernet, as one shape with holes in it. */
@Composable
fun Solid(name: String, colour: Color, high: Dp = 18.dp) {
    val shape = LocalLook.current.solid(name) ?: return
    val wide = shape.getDouble(0).toFloat(); val tall = shape.getDouble(1).toFloat()
    Canvas(Modifier.size(high * wide / 76f, high)) {
        val part = this.size.height / 76f
        val path = Path().apply { fillType = PathFillType.EvenOdd }
        val boxes = shape.getJSONArray(2); val hole = shape.getJSONArray(3); val down = (76f - tall) / 2
        for (k in 0 until boxes.length()) {
            fun n(at: Int) = boxes.getJSONArray(k).getDouble(at).toFloat() * part
            path.addRoundRect(RoundRect(n(0), n(1) + down * part, n(0) + n(2), n(1) + n(3) + down * part, CornerRadius(n(4))))
        }
        for (k in 0 until hole.length()) {
            val x = hole.getJSONArray(k).getDouble(0).toFloat() * part; val y = (hole.getJSONArray(k).getDouble(1).toFloat() + down) * part
            if (k == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        if (hole.length() > 0) path.close()
        drawPath(path, colour)
    }
}
