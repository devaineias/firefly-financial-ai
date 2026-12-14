package org.fireflyfinancialai.receipt_scanner

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    private val worker = Executors.newSingleThreadExecutor()
    private val prefs by lazy { getSharedPreferences("scanner", MODE_PRIVATE) }
    private var picker: MethodChannel.Result? = null
    private val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
    private fun folder(): Uri? = prefs.getString("folder", null)?.let(Uri::parse)?.takeIf { uri ->
        contentResolver.persistedUriPermissions.any { it.uri == uri && it.isWritePermission }
    }
    private fun folderLabel(): String? = folder()?.let { DocumentsContract.getTreeDocumentId(it) }
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "receipt_scanner/local").setMethodCallHandler { call, result ->
            when (call.method) {
                "folder" -> result.success(folderLabel())
                "chooseFolder" -> {
                    if (picker != null) { result.error("busy", "Folder picker already open", null); return@setMethodCallHandler }
                    picker = result
                    try { startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).addFlags(flags or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or Intent.FLAG_GRANT_PREFIX_URI_PERMISSION), 41) }
                    catch (e: Exception) { picker = null; result.error("picker", e.message, null) }
                }
                "quality" -> async(result) {
                    val w=call.argument<Int>("width")!!;val h=call.argument<Int>("height")!!
                    val g=Geometry.portrait(Geometry.Gray(w,h,call.argument<ByteArray>("bytes")!!))
                    val quad=Geometry.paper(g,call.argument<Boolean>("section")==true)
                    val sample=if(quad!=null)Geometry.interior(g,quad) else {
                        val sw=(g.w*.76).toInt().coerceAtLeast(32).coerceAtMost(g.w);val sh=(g.h*.76).toInt().coerceAtLeast(32).coerceAtMost(g.h)
                        Geometry.Gray(sw,sh,ByteArray(sw*sh){i->g[(g.w-sw)/2+i%sw,(g.h-sh)/2+i/sw].toByte()})
                    }
                    Quality.inspect(sample.data,sample.w,sample.h).map()+mapOf("paperDetected" to (quad!=null))
                }
                "settings" -> result.success(mapOf("width" to prefs.getInt("width",1200),"original" to prefs.getBoolean("original",false),"retain" to prefs.getBoolean("retain",true),"adaptiveExposure" to prefs.getBoolean("adaptiveExposure",true)))
                "setSettings" -> {
                    val width=call.argument<Int>("width")?:1200
                    if(width!=1200&&width!=1800){result.error("settings","Invalid width",null);return@setMethodCallHandler}
                    prefs.edit().putInt("width",width).putBoolean("original",call.argument<Boolean>("original")==true).putBoolean("retain",call.argument<Boolean>("retain")==true).putBoolean("adaptiveExposure",call.argument<Boolean>("adaptiveExposure")==true).apply();result.success(true)
                }
                "finalise" -> async(result) { ReceiptImages.finalise(localFile(call.argument<String>("path")!!),cacheDir,call.argument<Int>("width")?:1200).path }
                "inspectPhoto" -> async(result) { ReceiptImages.inspect(localFile(call.argument<String>("path")!!)) }
                "prepare" -> async(result) { ReceiptImages.prepare(localFile(call.argument<String>("path")!!), cacheDir, call.argument<Int>("width")!!, call.argument<Boolean>("section") == true) }
                "join" -> async(result) { ReceiptImages.join(localFile(call.argument<String>("previous")!!), localFile(call.argument<String>("next")!!), cacheDir) }
                "manualPreview" -> async(result) { ReceiptImages.manualPreview(localFile(call.argument<String>("previous")!!),localFile(call.argument<String>("next")!!),cacheDir) }
                "manualJoin" -> async(result) { ReceiptImages.manualJoin(localFile(call.argument<String>("previous")!!),localFile(call.argument<String>("next")!!),cacheDir,call.argument<Double>("previousFraction")!!,call.argument<Double>("nextFraction")!!).path }
                "archive" -> async(result) { archive(call.argument<List<String>>("paths") ?: emptyList()) }
                "clearArchive" -> async(result) { File(filesDir,"originals").deleteRecursively(); true }
                "archiveSize" -> async(result) { File(filesDir,"originals").walkTopDown().filter { it.isFile }.sumOf { it.length() } }
                "savePack" -> async(result) { savePack(call.argument<List<String>>("paths") ?: emptyList()) }
                "save" -> async(result) { save(localFile(call.argument<String>("path")!!)) }
                else -> result.notImplemented()
            }
        }
    }
    private fun localFile(path: String): File {
        val f = File(path).canonicalFile
        require(f.isFile && (f.path.startsWith(cacheDir.canonicalPath + File.separator) ||
            f.path.startsWith(filesDir.canonicalPath + File.separator) ||
            externalCacheDir?.canonicalPath?.let { f.path.startsWith(it + File.separator) } == true ||
            getExternalFilesDir(null)?.canonicalPath?.let { f.path.startsWith(it + File.separator) } == true)) { "Invalid local image path" }
        return f
    }
    private fun async(result: MethodChannel.Result, block: () -> Any?) {
        worker.execute {
            try { val value = block(); runOnUiThread { result.success(value) } }
            catch (e: Exception) { runOnUiThread { result.error("scanner", e.message ?: "Operation failed", null) } }
        }
    }
    @Deprecated("Activity result bridge")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 41) return
        val reply = picker ?: return
        picker = null
        val uri = data?.data
        if (resultCode != Activity.RESULT_OK || uri == null) { reply.success(folderLabel()); return }
        try {
            // Accept only local Android shared-storage folders, not cloud providers.
            require(uri.authority == "com.android.externalstorage.documents") { "Select a local device folder" }
            val granted = (data?.flags ?: 0) and flags
            require((granted and Intent.FLAG_GRANT_WRITE_URI_PERMISSION) != 0) { "Write access not granted" }
            val old = folder()
            contentResolver.takePersistableUriPermission(uri, granted)
            prefs.edit().putString("folder", uri.toString()).apply()
            if (old != null && old != uri) {
                val p = contentResolver.persistedUriPermissions.firstOrNull { it.uri == old }
                if (p != null) runCatching { contentResolver.releasePersistableUriPermission(old,
                    (if (p.isReadPermission) Intent.FLAG_GRANT_READ_URI_PERMISSION else 0) or
                    (if (p.isWritePermission) Intent.FLAG_GRANT_WRITE_URI_PERMISSION else 0)) }
            }
            reply.success(folderLabel())
        } catch (e: Exception) { reply.error("folder", e.message, null) }
    }
    private fun archive(paths: List<String>): String {
        require(paths.size in 1..16) { "Invalid original count" }
        val inputs=paths.map(::localFile)
        val base=File(filesDir,"originals")
        val existing=base.walkTopDown().filter { it.isFile }.sumOf { it.length() }
        require(existing+inputs.sumOf { it.length() } <= 512L*1024*1024) { "Original archive full; clear it or disable retention" }
        val dir=File(base,"scan-${UUID.randomUUID()}"); require(dir.mkdirs()) { "Cannot create originals archive" }
        try { inputs.forEachIndexed { i,f -> f.copyTo(File(dir,"section-${i+1}.jpg")) }; return dir.name }
        catch(e:Exception){dir.deleteRecursively();throw e}
    }
    private fun savePack(paths: List<String>): String {
        val inputs=paths.map(::localFile)
        val pack=File(cacheDir,"bundle-${UUID.randomUUID()}.receiptpack")
        try {
            ReceiptPack.write(inputs,pack)
            return publish(pack,"receiptpack")
        } finally { pack.delete() }
    }
    private fun save(file: File): String {
        require(file.length()<=20L*1024*1024){"Image exceeds receipt sorter 20 MiB limit; use an optimised profile"}
        // Camera plugin outputs JPEG. Do not silently rename other formats as JPEG.
        file.inputStream().use { require(it.read() == 0xff && it.read() == 0xd8) { "Capture is not a JPEG" } }
        return publish(file,"jpg")
    }
    private fun publish(file: File, extension: String): String {
        val tree = folder() ?: error("Choose your local receipt folder first")
        require(extension in listOf("jpg","receiptpack"))
        val parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        val name = "receipt-${System.currentTimeMillis()}-${UUID.randomUUID().toString().take(8)}"
        val temp = DocumentsContract.createDocument(contentResolver,parent,"application/octet-stream","$name.part")
            ?: error("Cannot create temporary file")
        try {
            contentResolver.openOutputStream(temp,"w")?.use { out -> file.inputStream().use { it.copyTo(out) } }
                ?: error("Cannot write receipt")
            val finalUri = DocumentsContract.renameDocument(contentResolver,temp,"$name.$extension") ?: error("Cannot publish receipt")
            return runCatching { contentResolver.query(finalUri,arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME),null,null,null)?.use {
                if (it.moveToFirst()) it.getString(0) else "$name.$extension"
            } }.getOrNull() ?: "$name.$extension"
        } catch (e: Exception) { runCatching { DocumentsContract.deleteDocument(contentResolver,temp) }; throw e }
    }
    override fun onDestroy() { worker.shutdown(); super.onDestroy() }
}
