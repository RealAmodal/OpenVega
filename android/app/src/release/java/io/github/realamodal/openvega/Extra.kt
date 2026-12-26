package io.github.realamodal.openvega

import android.content.Context
import com.chaquo.python.PyObject

/** Only in test builds: see src/debug. */
@Suppress("UNUSED_PARAMETER")
class Extra(context: Context) {
    val kind: String? = null
    fun line(): Any = error("only in test builds")
    fun frames(heard: PyObject): Any = error("only in test builds")
}
