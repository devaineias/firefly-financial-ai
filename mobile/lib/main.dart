import 'dart:async';
import 'dart:io';
import 'dart:math' as math;
import 'package:camera/camera.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

const bridge = MethodChannel('receipt_scanner/local');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
  runApp(const ScannerApp());
}

class ScannerApp extends StatelessWidget {
  const ScannerApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    debugShowCheckedModeBanner: false,
    title: 'Receipt Scanner',
    theme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff399b85), brightness: Brightness.dark), useMaterial3: true),
    home: const ScannerPage(),
  );
}

class Quality {
  final Map<String, dynamic> data;
  Quality(this.data);
  List<String> get issues => List<String>.from(data['issues'] as List? ?? const []);
  bool get good => issues.isEmpty;
  String get resolution => '${data['width']} × ${data['height']}';
  double get sharpness => (data['sharpness'] as num).toDouble();
}

class ScannerPage extends StatefulWidget {
  const ScannerPage({super.key});
  @override
  State<ScannerPage> createState() => _ScannerPageState();
}

class _ScannerPageState extends State<ScannerPage> with WidgetsBindingObserver {
  CameraController? _camera;
  List<CameraDescription> _rear = [];
  int _lens = 0;
  bool _foreground = true, _busy = false, _analyzing = false, _torch = false;
  bool _streamFailed = false;
  String? _error, _folder, _photo, _capturePreset;
  Quality? _live, _finalQuality;
  bool _continuous = false, _recording = false, _stopRequested = false, _retain = true;
  Timer? _burstTimer;
  static const int _maxFrames = 6;
  final Map<String, Quality> _frameQuality = {};
  bool _archived = false, _originalProfile = false, _adaptiveExposure = true;
  double _ev=0;
  int _lastEv=-10000;
  bool _uncertain = false;
  int _width = 1200;
  final List<String> _originals = [];
  final Set<String> _files = {};
  int _lastCapture = -10000;
  String? _notice, _reviewPath;
  bool _originalExport = false;
  void _track(String path) => _files.add(path);
  Future<void> _discard(String? path) async {
    if (path == null) return;
    try { await File(path).delete(); } catch (_) {}
    _files.remove(path);
  }
  Future<void> _clearScan() async {
    _burstTimer?.cancel();
    for (final p in _files.toList()) { await _discard(p); }
    _update(() { _originals.clear(); _frameQuality.clear(); _photo=null; _finalQuality=null;
      _archived=false; _recording=false; _stopRequested=false; _notice=null; _uncertain=false; _reviewPath=null; _originalExport=false; });
  }
  Uint8List? _previous;
  double? _motion;
  int _goodFrames = 0, _generation = 0;
  final Stopwatch _clock = Stopwatch()..start();
  int _lastFrame = -1000;
  Future<void> _queue = Future.value();

  void _update(VoidCallback fn) { if (mounted) setState(fn); }
  void _enqueue(Future<void> Function() action) {
    _queue = _queue.then((_) async {
      if (!mounted) return;
      try { await action(); } catch (e) { _update(() { _error = e.toString(); _busy = false; }); }
    });
  }
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _enqueue(() async {
      _folder = await bridge.invokeMethod<String>('folder');
      final settings=await bridge.invokeMapMethod<String,dynamic>('settings');
      if(settings!=null){_width=settings['width'] as int? ?? 1200;_originalProfile=settings['original']==true;_retain=settings['retain']!=false;_adaptiveExposure=settings['adaptiveExposure']!=false;}
      await _openCamera();
    });
  }
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _foreground = true;
      _enqueue(() async { if (_photo == null) await _openCamera(); });
    } else if (state == AppLifecycleState.paused || state == AppLifecycleState.detached || state == AppLifecycleState.hidden) {
      _foreground = false; _recording=false; _stopRequested=false; _burstTimer?.cancel();
      _enqueue(_closeCamera);
    }
  }
  @override
  void dispose() {
    _burstTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    _foreground = false;
    final c = _camera;
    _camera = null;
    if (c != null) unawaited(c.dispose());
    super.dispose();
  }
  void _resetLive() {
    _generation++; _live = null; _previous = null; _motion = null;
    _goodFrames = 0; _lastFrame = -1000; _streamFailed = false;
  }
  Future<void> _closeCamera() async {
    final c = _camera;
    _camera = null; _resetLive(); _torch = false;
    _update(() {});
    if (c != null) await c.dispose();
  }
  Future<void> _openCamera() async {
    if (!_foreground || _camera != null || _photo != null || !mounted) return;
    _update(() { _busy = true; _error = null; });
    try {
      if (_rear.isEmpty) {
        _rear = (await availableCameras()).where((c) => c.lensDirection == CameraLensDirection.back).toList();
      }
      if (_rear.isEmpty) throw StateError('No rear camera available');
      Object? failure;
      for (final preset in [ResolutionPreset.max, ResolutionPreset.veryHigh, ResolutionPreset.high]) {
        final c = CameraController(_rear[_lens], preset, enableAudio: false, imageFormatGroup: ImageFormatGroup.yuv420);
        try {
          await c.initialize();
          if (!mounted || !_foreground) { await c.dispose(); return; }
          await c.lockCaptureOrientation(DeviceOrientation.portraitUp);
          try { await c.setFocusMode(FocusMode.auto); } catch (_) {}
          try { await c.setExposureMode(ExposureMode.auto); } catch (_) {}
          try { await c.setFlashMode(FlashMode.off); } catch (_) {}
          _camera = c; _capturePreset = preset.name; _ev=0; _lastEv=-10000; _resetLive();
          try { await c.startImageStream(_onFrame); }
          catch (_) { _streamFailed = true; }
          if (!mounted || !_foreground) { await _closeCamera(); return; }
          return;
        } catch (e) {
          failure = e;
          if (_camera == c) _camera = null;
          try { await c.dispose(); } catch (_) {}
          if (e is CameraException && e.code.contains('Access')) rethrow;
        }
      }
      throw StateError('Could not initialize camera: $failure');
    } finally { _update(() { _busy = false; }); }
  }

  // Sample the full Y plane for native paper-edge detection and quality checks.
  // The on-screen rectangle is guidance, not a calibrated boundary overlay.
  void _onFrame(CameraImage frame) async {
    final now = _clock.elapsedMilliseconds;
    if (!mounted || !_foreground || _busy || _analyzing || now - _lastFrame < 450) return;
    if (frame.format.group != ImageFormatGroup.yuv420 || frame.planes.isEmpty) {
      _update(() { _streamFailed = true; }); return;
    }
    _analyzing = true; _lastFrame = now;
    final generation = _generation;
    try {
      final p = frame.planes.first;
      final rw = frame.width, rh = frame.height;
      final left = (frame.width - rw) ~/ 2, top = (frame.height - rh) ~/ 2;
      final scale = math.min(1.0, 640 / math.max(rw, rh));
      final w = (rw * scale).round(), h = (rh * scale).round();
      if (w < 32 || h < 32) return;
      final sample = Uint8List(w * h);
      final pixelStride = p.bytesPerPixel ?? 1;
      for (var y = 0; y < h; y++) {
        final row = (top + y * rh ~/ h) * p.bytesPerRow;
        for (var x = 0; x < w; x++) {
          final i = row + (left + x * rw ~/ w) * pixelStride;
          if (i >= p.bytes.length) throw StateError('Unexpected camera plane layout');
          sample[y * w + x] = p.bytes[i];
        }
      }
      double? motion;
      final previous = _previous;
      if (previous != null && previous.length == sample.length) {
        var delta = 0, count = 0;
        for (var i = 0; i < sample.length; i += 8) { delta += (sample[i] - previous[i]).abs(); count++; }
        motion = delta / count;
      }
      final map = await bridge.invokeMapMethod<String, dynamic>('quality', {'bytes': sample, 'width': w, 'height': h, 'section': _continuous});
      if (!mounted || generation != _generation || _busy || !_foreground || map == null) return;
      final q = Quality(map);
      _update(() {
        _streamFailed = false; _previous = sample; _motion = motion; _live = q;
        _goodFrames = q.good && motion != null && motion < 9 ? _goodFrames + 1 : 0;
      });
      if (_adaptiveExposure && _originals.isEmpty && motion != null && motion < 9 && now-_lastEv>2500 && !_torch) {
        final light=(q.data['brightness'] as num).toDouble();
        // Small bounded compensation, only when preview has some text detail.
        final detail=(q.data['edgePercent'] as num).toDouble();
        final delta=detail>1 && light<145 ? .33 : light>248 && q.issues.any((s)=>s.contains('contrast')) ? -.33 : 0.0;
        if(delta!=0 && (_ev+delta).abs()<=1.01) {
          _lastEv=now;
          _enqueue(() async {
            final c=_camera;
            if(c==null || _busy || !_foreground || _originals.isNotEmpty) return;
            try { final low=await c.getMinExposureOffset(); final high=await c.getMaxExposureOffset();
              final target=(_ev+delta).clamp(low,high).toDouble();
              if((target-_ev).abs()>.01) { final applied=await c.setExposureOffset(target);_update((){_ev=applied;_goodFrames=0;}); }
            } catch (_) { _update((){_adaptiveExposure=false;}); }
          });
        }
      }
    } catch (_) {
      if (generation == _generation) _update(() { _streamFailed = true; _live = null; _goodFrames = 0; });
    } finally { _analyzing = false; }
  }
  // High-resolution stills, not a video file. Capture is independent of
  // paper-edge detection and overlap registration. Never discard a usable photo
  // merely because the preview quality heuristic or a matcher is uncertain.
  void _startBurst() {
    if (_busy || _camera == null || _recording || _originals.length >= _maxFrames) return;
    _update(() { _recording=true; _stopRequested=false; _error=null; });
    _capture();
    _burstTimer?.cancel();
    _burstTimer=Timer.periodic(const Duration(milliseconds: 350), (_) {
      if (!_recording || !_foreground || _busy || _camera==null) return;
      final elapsed=_clock.elapsedMilliseconds-_lastCapture;
      // Prefer a stable preview but don't get stuck waiting for perfect edges.
      if (elapsed>=1400 && ((_motion ?? 99)<12 || elapsed>=2600)) _capture();
    });
  }
  void _stopBurst() {
    _burstTimer?.cancel();
    _update(() { _recording=false; _stopRequested=true; });
    if (!_busy) _finishScan();
  }
  void _capture() {
    if (_busy || _camera == null) return;
    if (_continuous && _originals.length>=_maxFrames) { _stopBurst(); return; }
    _update(() { _busy = true; _error = null; });
    _enqueue(() async {
      String? raw, prepared;
      bool accepted = false;
      try {
        final c = _camera;
        if (c == null || !_foreground) return;
        _generation++;
        if (c.value.isStreamingImages) await c.stopImageStream();
        final shot = await c.takePicture();
        final originalPath=shot.path; raw=originalPath; _track(originalPath);
        if (!mounted) return;
        if (_continuous) {
          // Keep the entire uncropped JPEG: handheld curved receipts and fingers
          // can defeat the cropper. Quality inspection is deferred to review.
          _update(() { _originals.add(originalPath); _lastCapture=_clock.elapsedMilliseconds;
            _notice='${_originals.length} photos collected. Move down slowly.'; });
          accepted=true;
          if (_originals.length>=_maxFrames) { _burstTimer?.cancel(); _update(() { _recording=false; _stopRequested=true; }); }
          if (!_stopRequested && _foreground) {
            _resetLive();
            try { await c.startImageStream(_onFrame); } catch (_) { _streamFailed=true; }
          }
        } else {
          final result = _originalProfile ? <String,dynamic>{'path':raw,'cropped':false} :
            await bridge.invokeMapMethod<String,dynamic>('prepare',{'path':raw,'width':_width,'section':false});
          if (result == null) throw StateError('No image result');
          final preparedPath=result['path'] as String; prepared=preparedPath; _track(preparedPath);
          final map = await bridge.invokeMapMethod<String,dynamic>('inspectPhoto',{'path':preparedPath});
          if (map == null) throw StateError('No quality result');
          _update(() { _originals.add(originalPath); _photo=preparedPath; _reviewPath=null; _originalExport=false;
            _finalQuality=Quality(map); _notice=result['warning'] as String?; _uncertain=result['warning'] != null; });
          accepted=true;
          await _closeCamera();
        }
      } catch (e) {
        _burstTimer?.cancel();
        final message='Capture failed: $e. Previously collected photos are kept.';
        _update(() { _recording=false; _error=message; });
        if (_foreground && _photo==null) {
          try { final c=_camera; if(c==null || !c.value.isInitialized) { await _closeCamera(); await _openCamera(); }
            else if(!c.value.isStreamingImages) { _resetLive(); await c.startImageStream(_onFrame); }
          } catch (_) {}
        }
        _update(() { _error=message; });
      } finally {
        if (!accepted) { for (final path in {raw,prepared}) { await _discard(path); } }
        _update(() { _busy=false; });
        if (_stopRequested && _foreground && mounted) _finishScan();
      }
    });
  }
  void _finishScan() {
    if (_busy) return;
    _burstTimer?.cancel();
    _update(() { _recording=false; _stopRequested=false; });
    if (_originals.isEmpty) return;
    _update(() { _busy=true; _photo=_originals.first; _reviewPath=null; _finalQuality=null; });
    _enqueue(() async {
      try {
        await _closeCamera();
        for (final path in _originals) {
          if (_frameQuality.containsKey(path)) continue;
          try { final q=await bridge.invokeMapMethod<String,dynamic>('inspectPhoto',{'path':path});
            if(q!=null) _update(() { _frameQuality[path]=Quality(q); });
          } catch (_) { /* Keep source photo, never discard on a heuristic failure. */ }
        }
        _update(() { _notice='Check header, all product rows, total and payment footer across the photos.'; });
      } finally { _update(() { _busy=false; }); }
    });
  }
  void _resumeScan() {
    if (_busy || !_continuous || _archived || _originals.length>=_maxFrames) return;
    _update(() { _photo=null; _reviewPath=null; _originalExport=false; _finalQuality=null; _recording=false; _stopRequested=false; });
    _enqueue(_openCamera);
  }
  void _removeFrame() {
    if (_busy || _originals.length<2 || _archived) return;
    final path=_reviewPath ?? _photo!;
    _update(() { _originals.remove(path); _frameQuality.remove(path); _photo=_originals.first; _reviewPath=null; });
    unawaited(_discard(path));
  }
  Future<void> _settings() async {
    if (_busy || _originals.isNotEmpty) return;
    final bytes=await bridge.invokeMethod<int>('archiveSize') ?? 0;
    if(!mounted || _busy) return;
    await showDialog<void>(context:context,builder:(context)=>AlertDialog(title:const Text('Scanner settings'),content:StatefulBuilder(builder:(context,local)=>Column(mainAxisSize:MainAxisSize.min,children:[
      DropdownButton<String>(isExpanded:true,value:_originalProfile?'original':_width.toString(),items:const [DropdownMenuItem(value:'1200',child:Text('Standard • 1200 px width')),DropdownMenuItem(value:'1800',child:Text('High detail • 1800 px width')),DropdownMenuItem(value:'original',child:Text('Original (quick only)'))],onChanged:(v){if(v==null)return; _update(() { _originalProfile=v=='original'; if(!_originalProfile)_width=int.parse(v); });local((){});}),
      SwitchListTile(title:const Text('Adaptive exposure'),subtitle:const Text('Small adjustments before first capture; torch stays manual.'),value:_adaptiveExposure,onChanged:(v){_update((){_adaptiveExposure=v;});local((){});}),
      SwitchListTile(title:const Text('Keep originals privately'),subtitle:const Text('On-device archive; not synced. 512 MiB limit.'),value:_retain,onChanged:(v){_update((){_retain=v;});local((){});}),
      Text('Archive: ${(bytes/1048576).toStringAsFixed(1)} MiB'),
      TextButton(onPressed:() async { final yes=await showDialog<bool>(context:context,builder:(context)=>AlertDialog(title:const Text('Delete all retained originals?'),content:const Text('Exported receipts are unaffected.'),actions:[TextButton(onPressed:()=>Navigator.pop(context,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(context,true),child:const Text('Delete'))]));if(yes==true){await bridge.invokeMethod<bool>('clearArchive');if(context.mounted)Navigator.pop(context);} },child:const Text('Clear original archive')),
    ])),actions:[TextButton(onPressed:()=>Navigator.pop(context),child:const Text('Done'))]));
    try { await bridge.invokeMethod<bool>('setSettings',{'width':_width,'original':_originalProfile,'retain':_retain,'adaptiveExposure':_adaptiveExposure}); }
    catch(e){_update((){_error='Settings not saved: $e';});}
  }
  Future<void> _chooseFolder() async {
    if (_busy) return;
    _update(() { _busy = true; _error = null; });
    try {
      final folder = await bridge.invokeMethod<String>('chooseFolder');
      _update(() { _folder = folder; });
    } catch (e) { _update(() { _error = 'Folder selection failed: $e'; }); }
    finally { _update(() { _busy = false; }); }
  }
  void _retake() {
    if (_busy) return;
    _update(() { _busy=true; _error=null; });
    _enqueue(() async { await _clearScan(); await _openCamera(); _update(() { _busy=false; }); });
  }
  Future<void> _save() async {
    if (_busy || _photo == null) return;
    if (_folder == null) { await _chooseFolder(); return; }
    if (_finalQuality?.good != true || _uncertain || _continuous || _originalExport) {
      final proceed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
        title: Text(_continuous ? 'Verify receipt coverage' : 'Save despite quality warning?'),
        content: Text(_continuous ? 'Check that the photos together show the header, every product line, total and payment footer clearly. No automatic coverage or OCR verification yet. Keep the paper if any text is missing or unreadable.' : 'Verify every product, total and payment footer is present and readable. Quality checks do not prove completeness.'),
        actions: [TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(_continuous?'Save photos':'Save anyway'))],
      ));
      if (proceed != true || !mounted) return;
    }
    _update(() { _busy = true; _error = null; });
    try {
      final path = _originalExport && !_continuous && _originals.isNotEmpty ? _originals.first : _photo!;
      if (_retain && !_archived && _originals.isNotEmpty) { await bridge.invokeMethod<String>('archive',{'paths':_originals}); _archived=true; }
      final name = _continuous ? await bridge.invokeMethod<String>('savePack', {'paths':_originals}) : await bridge.invokeMethod<String>('save', {'path': path});
      if (name == null) throw StateError('No save confirmation');
      await _clearScan();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Saved $name to receipt folder')));
      _enqueue(_openCamera);
    } catch (e) { _update(() { _error = 'Save failed: $e'; }); }
    finally { _update(() { _busy = false; }); }
  }
  void _toggleTorch() {
    if (_busy) return;
    _enqueue(() async {
      final c = _camera; if (c == null) return;
      await c.setFlashMode(_torch ? FlashMode.off : FlashMode.torch);
      _update(() { _torch = !_torch; _goodFrames = 0; });
    });
  }
  void _focus() {
    if (_busy) return;
    _enqueue(() async {
      final c = _camera; if (c == null) return;
      const center = Offset(.5,.5);
      if (c.value.focusPointSupported) await c.setFocusPoint(center);
      if (c.value.exposurePointSupported) await c.setExposurePoint(center);
      _update(() { _goodFrames = 0; });
    });
  }
  void _nextLens() {
    if (_busy || _rear.length < 2 || _originals.isNotEmpty) return;
    _update(() { _busy = true; });
    _enqueue(() async { await _closeCamera(); _lens = (_lens + 1) % _rear.length; await _openCamera(); });
  }
  Widget _qualityPanel(Quality? q, {required bool finalPhoto}) {
    final ready = finalPhoto ? q?.good == true : _goodFrames >= 3 && !_streamFailed;
    final title = q == null ? (_streamFailed ? 'Live checks unavailable' : 'Checking image…') :
      q.good ? (ready ? 'Quality checks passed' : 'Hold steady…') : 'Improve capture';
    final color = ready ? const Color(0xff79dcb6) : const Color(0xffffc979);
    return Card(margin: EdgeInsets.zero, child: Padding(padding: const EdgeInsets.all(14), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [Icon(ready ? Icons.check_circle_outline : Icons.info_outline, color: color), const SizedBox(width: 8), Expanded(child: Text(title, style: TextStyle(color: color, fontWeight: FontWeight.w600, fontSize: 17)))]),
      if (q != null) ...[
        const SizedBox(height: 8),
        Wrap(spacing: 8, runSpacing: 4, children: [
          Chip(label: Text('Light ${q.data['brightness']}/255')),
          Chip(label: Text('Contrast ${q.data['contrast']}')),
          Chip(label: Text('Sharpness ${q.sharpness.toStringAsFixed(2)}')),
          if (finalPhoto) Chip(label: Text(q.resolution)),
          if (!finalPhoto) Chip(label: Text(q.data['paperDetected']==true?'Paper detected':'Edges uncertain')),
          if (finalPhoto && (q.data['sectionsChecked'] as int? ?? 1)>1) Chip(label:Text('${q.data['sectionsChecked']} regions checked')),
        ]),
        if (!finalPhoto && q.data['paperDetected']!=true && !_continuous) const Text('• Paper edges uncertain; keep the receipt fully visible'),
        for (final issue in q.issues) Padding(padding: const EdgeInsets.only(top: 4), child: Text('• $issue')),
        if (!finalPhoto && (_motion ?? 0) >= 9) const Text('• Movement or exposure change detected'),
      ],
      const SizedBox(height: 4),
      Text(finalPhoto ? 'Zoom in to check the smallest text and payment footer. These checks do not verify OCR or receipt completeness.' : (_continuous ? 'Move slowly from header to payment footer. Keep text in view; overlap is helpful but not required during capture.' : 'Keep the full receipt in view, including the payment footer. Tap preview to refocus at centre.'), style: Theme.of(context).textTheme.bodySmall),
    ])));
  }
  Widget _preview() {
    final c = _camera;
    if (c == null || !c.value.isInitialized) return Center(child: _busy ? const CircularProgressIndicator() : FilledButton(onPressed: () => _enqueue(_openCamera), child: const Text('Open camera')));
    return LayoutBuilder(builder: (context, constraints) => Center(child: GestureDetector(onTap: _focus, child: AspectRatio(aspectRatio: 1 / c.value.aspectRatio, child: Stack(fit: StackFit.expand, children: [
      CameraPreview(c),
      IgnorePointer(child: FractionallySizedBox(widthFactor: .82, heightFactor: .92, child: DecoratedBox(decoration: BoxDecoration(border: Border.all(color: _goodFrames >= 3 ? const Color(0xff79dcb6) : Colors.white70, width: 2), borderRadius: BorderRadius.circular(12))))),
      Positioned(top: 12, left: 12, child: DecoratedBox(decoration: const BoxDecoration(color: Colors.black54), child: Padding(padding: const EdgeInsets.all(5), child: Text(_continuous ? 'Scan from top to bottom' : 'Include all receipt edges')))),
    ])))));
  }
  Widget _captureLayout() {
    final q=_live;
    final status=_error!=null?'Capture error — tap for details':_recording?
      (_busy?'Capturing photo…':'Move down slowly'):_busy?'Preparing camera…':
      q==null?'Frame the receipt':!q.good?q.issues.first:'Ready';
    return Column(children:[
      SizedBox(height:52,child:Padding(padding:const EdgeInsets.symmetric(horizontal:12,vertical:4),child:
        SegmentedButton<bool>(segments:const [ButtonSegment(value:false,label:Text('Quick'),icon:Icon(Icons.camera_alt)),ButtonSegment(value:true,label:Text('Scan'),icon:Icon(Icons.document_scanner))],
          selected:{_continuous},onSelectionChanged:_busy||_recording||_originals.isNotEmpty?null:(v)=>_update((){_continuous=v.first;})))),
      Expanded(child:ColoredBox(color:Colors.black,child:_preview())),
      SizedBox(height:52,child:InkWell(onTap:()=>showDialog<void>(context:context,builder:(context)=>AlertDialog(
        title:const Text('Capture details'),content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,children:[if(_error!=null)Text(_error!),_qualityPanel(_live,finalPhoto:false),if(_notice!=null)Text(_notice!),if(_capturePreset!=null)Text('Capture preset: $_capturePreset') ])),actions:[TextButton(onPressed:()=>Navigator.pop(context),child:const Text('Close'))])),
        child:Padding(padding:const EdgeInsets.symmetric(horizontal:12),child:Row(children:[Icon(_recording?Icons.fiber_manual_record:Icons.info_outline),const SizedBox(width:8),Expanded(child:Text(status,maxLines:2,overflow:TextOverflow.ellipsis)),const Icon(Icons.expand_more)])))),
      if(_continuous) SizedBox(height:44,child:Row(children:[const SizedBox(width:12),Expanded(child:Text('${_originals.length} / $_maxFrames photos')),
        TextButton(onPressed:_busy||_recording||_originals.isEmpty?null:_retake,child:const Text('Discard')),
        TextButton(onPressed:_busy||_recording||_originals.isEmpty?null:_finishScan,child:const Text('Review'))])),
      SizedBox(height:4,child:_busy?const LinearProgressIndicator():const SizedBox.shrink()),
      Padding(padding:const EdgeInsets.fromLTRB(12,6,12,10),child:SizedBox(width:double.infinity,height:62,child:FilledButton.icon(
        // Stop stays tappable even during an in-flight capture.
        onPressed:_recording?_stopBurst:(_busy||_camera==null?null:(_continuous?_startBurst:_capture)),
        icon:Icon(_recording?Icons.stop:Icons.camera_alt),label:Text(_recording?'Stop & review':_continuous?'Start scanning':'Capture receipt')))),
    ]);
  }

  Widget _bundleReview() {
    final path=_reviewPath??_photo!;
    final i=_originals.indexOf(path);
    final q=_frameQuality[path];
    return Column(children:[
      Expanded(child:ColoredBox(color:Colors.black,child:InteractiveViewer(minScale:1,maxScale:20,child:Center(child:Image.file(File(path),key:ValueKey(path),fit:BoxFit.contain))))),
      SizedBox(height:84,child:ListView.builder(scrollDirection:Axis.horizontal,itemCount:_originals.length,itemBuilder:(context,index){
        final f=_originals[index];return Padding(padding:const EdgeInsets.all(4),child:InkWell(onTap:()=>_update((){_reviewPath=f;}),child:Container(width:70,decoration:BoxDecoration(border:Border.all(color:f==path?const Color(0xff79dcb6):Colors.transparent,width:2)),child:Stack(fit:StackFit.expand,children:[Image.file(File(f),fit:BoxFit.cover,cacheWidth:180),Align(alignment:Alignment.bottomCenter,child:ColoredBox(color:Colors.black87,child:Text('${index+1}',style:const TextStyle(color:Colors.white))))]))));})),
      Padding(padding:const EdgeInsets.symmetric(horizontal:12),child:Text('Photo ${i+1}/${_originals.length} · ${q==null?(_busy?'Checking detail…':'Quality unknown'):q.good?'Quality checks passed':q.issues.join('; ')}',maxLines:2,overflow:TextOverflow.ellipsis)),
      const Padding(padding:EdgeInsets.all(8),child:Text('Check header, every item, total and payment footer before discarding paper. Coverage is not automatically verified.',textAlign:TextAlign.center)),
      if(_error!=null)Padding(padding:const EdgeInsets.all(8),child:Text(_error!,maxLines:3,overflow:TextOverflow.ellipsis)),
      Row(mainAxisAlignment:MainAxisAlignment.spaceEvenly,children:[TextButton(onPressed:_busy||_archived||_originals.length<2?null:_removeFrame,child:const Text('Remove photo')),TextButton(onPressed:_busy||_archived||_originals.length>=_maxFrames?null:_resumeScan,child:const Text('Add photos')),TextButton(onPressed:_busy?null:_retake,child:const Text('Discard'))]),
      Padding(padding:const EdgeInsets.fromLTRB(12,4,12,12),child:SizedBox(width:double.infinity,height:56,child:FilledButton.icon(onPressed:_busy?null:_save,icon:const Icon(Icons.save_outlined),label:Text(_folder==null?'Choose folder':'Save receipt')))),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final review = _photo != null;
    return Scaffold(
      appBar: AppBar(title: Text(review ? 'Review receipt' : 'Receipt Scanner'), actions: [
        if (!review) IconButton(onPressed: _busy || _rear.length < 2 || _originals.isNotEmpty ? null : _nextLens, icon: const Icon(Icons.cameraswitch_outlined), tooltip: 'Change rear lens'),
        if (!review) IconButton(onPressed: _busy || _recording || _camera == null ? null : _toggleTorch, icon: Icon(_torch ? Icons.flashlight_on : Icons.flashlight_off), tooltip: 'Toggle torch'),
        if (!review) IconButton(onPressed: _busy || _originals.isNotEmpty ? null : _settings, icon: const Icon(Icons.settings), tooltip: 'Scanner settings'),
        IconButton(onPressed: _busy || _recording ? null : _chooseFolder, icon: const Icon(Icons.folder_open_outlined), tooltip: 'Choose sync folder'),
      ]),
      body: SafeArea(child: !review ? _captureLayout() : _continuous ? _bundleReview() : Column(children: [
        Expanded(child: ColoredBox(color: Colors.black, child: InteractiveViewer(minScale: 1, maxScale: 20, child: Center(child: Image.file(File(_reviewPath ?? _photo!), key: ValueKey(_reviewPath ?? _photo), fit: BoxFit.contain))))),
        Flexible(fit: FlexFit.loose, child: SingleChildScrollView(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (_busy) const LinearProgressIndicator(),
          if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
          if (_notice != null) Padding(padding:const EdgeInsets.symmetric(vertical:6),child:Text(_notice!)),
          _qualityPanel(_finalQuality, finalPhoto: true),
          const SizedBox(height: 8),
          Text(_folder == null ? 'No export folder selected' : 'Export: $_folder', maxLines: 2, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 10),
          if (_originals.isNotEmpty) ...[
            DropdownButton<String>(isExpanded:true,value:_reviewPath ?? _photo!,items:[
              DropdownMenuItem(value:_photo!,child:const Text('Review export image')),
              for(var i=0;i<_originals.length;i++) if(_originals[i]!=_photo) DropdownMenuItem(value:_originals[i],child:Text('Original photo ${i+1}')),
            ],onChanged:_busy?null:(v)=>_update((){_reviewPath=v==_photo?null:v;})),
            if (!_continuous && _originals.first!=_photo) SwitchListTile(title:const Text('Export original instead'),subtitle:const Text('Use if automatic cropping missed any text.'),value:_originalExport,onChanged:_busy?null:(v)=>_update((){_originalExport=v;_reviewPath=v?_originals.first:null;})),
            
          ],
          Row(children: [Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : _retake, icon: const Icon(Icons.refresh), label: Text(_continuous?'Discard scan':'Retake'))), const SizedBox(width: 10), Expanded(child: FilledButton.icon(onPressed: _busy ? null : _save, icon: const Icon(Icons.save_outlined), label: Text(_folder == null ? 'Choose folder' : 'Save receipt')))])
        ]))),
      ])),
    );
  }
}

