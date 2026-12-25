import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

import 'api.dart';
import 'care.dart';
import 'theme.dart';

class Chat extends StatefulWidget {
  const Chat({super.key, required this.api, required this.member, required this.onSignOut,
    required this.onChanged, required this.onNotifications});
  final Api api;
  final Json member;
  final Future<void> Function() onSignOut, onChanged, onNotifications;

  @override
  State<Chat> createState() => _ChatState();
}

class _ChatState extends State<Chat> with WidgetsBindingObserver {
  final text = TextEditingController();
  final scroll = ScrollController();
  final recorder = AudioRecorder();
  final player = AudioPlayer();
  final speech = FlutterTts();
  final picker = ImagePicker();
  final random = Random.secure();
  List<Json> messages = [];
  Timer? poll, recordLimit;
  bool loading = false, sending = false, recording = false, mediaBusy = false;
  bool loaded = false;
  String? error, clip, selectedDay;
  Object? selectedOccurrence, speaking;
  DateTime? lastRoutineRefresh;
  int proposedRoutines = 0;
  Json? pending;

  bool get hi => widget.member['language'] == 'hi';
  String tr(String english, String hindi) => hi ? hindi : english;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    refresh();
    refreshRoutines();
    poll = Timer.periodic(const Duration(seconds: 8), (_) {
      if (WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
        refresh();
        final checked = lastRoutineRefresh;
        if (checked == null || DateTime.now().difference(checked).inSeconds >= 30) {
          refreshRoutines();
        }
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    poll?.cancel();
    recordLimit?.cancel();
    recorder.dispose();
    player.dispose();
    speech.stop();
    discardClip();
    text.dispose();
    scroll.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      refresh();
      refreshRoutines();
    }
  }

  Future<void> refresh() async {
    if (loading) return;
    loading = true;
    try {
      final data = await widget.api.call('/chat');
      final fresh = (data['messages'] as List).cast<Json>();
      if (!mounted) return;
      final nearEnd = !scroll.hasClients || scroll.position.extentAfter < 144;
      final changed = messages.isEmpty || fresh.isEmpty || fresh.last['id'] != messages.last['id'];
      setState(() { messages = fresh; loaded = true; });
      if (changed && nearEnd) scrollToEnd();
    } catch (e) {
      if (mounted && !loaded) setState(() => error = errorText(e));
    } finally {
      loading = false;
    }
  }

  void scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
    });
  }

  Future<void> refreshRoutines() async {
    lastRoutineRefresh = DateTime.now();
    try {
      final data = await widget.api.call('/me/routines');
      if (!mounted) return;
      final count = (data['routines'] as List).where((item) => item['state'] == 'proposed').length;
      if (count != proposedRoutines) setState(() => proposedRoutines = count);
    } catch (_) {
      // The routine screen can surface its own loading error.
    }
  }

  Future<void> openRoutines() async {
    await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => ParentRoutines(
      api: widget.api, hindi: hi, onNotifications: widget.onNotifications,
    )));
    if (mounted) await refreshRoutines();
  }

  Future<void> send(String body, {String kind = 'text', XFile? file}) async {
    if (pending != null || sending || recording || (kind == 'text' && body.trim().isEmpty)) return;
    sending = true;
    try {
      final encoded = file == null ? null : await encode(file);
      if (!mounted) return;
      final id = List.generate(16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
      setState(() {
        pending = {'client_id': id, 'body': body.trim(), 'kind': kind,
          if (selectedDay != null) 'day': selectedDay,
          if (selectedOccurrence != null) 'occurrence_id': selectedOccurrence,
          if (encoded != null) 'media': encoded};
      });
      if (kind == 'text' && text.text.trim() == body.trim()) text.clear();
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      sending = false;
    }
    if (mounted && pending != null) await retry();
  }

  Future<String> encode(XFile file) async {
    if (await file.length() > 3000000) throw Exception(tr('Choose a file smaller than 3 MB.', '3 MB से छोटी फ़ाइल चुनें।'));
    return base64Encode(await file.readAsBytes());
  }

  Future<void> retry() async {
    final outgoing = pending;
    if (outgoing == null || sending) return;
    setState(() { sending = true; error = null; });
    try {
      await widget.api.call('/chat', method: 'POST', data: outgoing);
      if (!mounted) return;
      if (outgoing['kind'] == 'voice') await discardClip();
      if (!mounted) return;
      setState(() { pending = null; selectedDay = null; selectedOccurrence = null; });
      await refresh();
      scrollToEnd();
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => sending = false);
    }
  }

  Future<void> attachment(ImageSource source) async {
    if (mediaBusy || pending != null || recording || sending) return;
    mediaBusy = true;
    try {
      final file = await picker.pickImage(source: source, maxWidth: 1280, imageQuality: 72);
      if (file != null && mounted) await send('', kind: 'photo', file: file);
    } catch (error) {
      if (mounted) setState(() => this.error = errorText(error));
    } finally {
      mediaBusy = false;
    }
  }

  Future<void> toggleRecord() async {
    if (mediaBusy || sending || pending != null) return;
    mediaBusy = true;
    try {
      if (recording) {
        recordLimit?.cancel();
        final path = await recorder.stop();
        if (mounted) setState(() { recording = false; clip = path; });
      } else {
        if (!await recorder.hasPermission()) {
          throw Exception(tr('Allow microphone access to record.', 'रिकॉर्ड करने के लिए माइक्रोफ़ोन की अनुमति दें।'));
        }
        final temp = await getTemporaryDirectory();
        await recorder.start(const RecordConfig(encoder: AudioEncoder.aacLc, bitRate: 32000,
          sampleRate: 16000, numChannels: 1), path: '${temp.path}/raju-${DateTime.now().microsecondsSinceEpoch}.m4a');
        if (!mounted) return;
        setState(() => recording = true);
        recordLimit = Timer(const Duration(seconds: 25), toggleRecord);
      }
    } catch (e) {
      if (mounted) setState(() { error = errorText(e); recording = false; });
    } finally {
      mediaBusy = false;
    }
  }

  Future<void> discardClip() async {
    final path = clip;
    clip = null;
    if (path != null) {
      try {
        await File(path).delete();
      } on FileSystemException {
        // The cache may already have been removed.
      }
    }
  }

  Future<void> speak(Json item) async {
    if (speaking != null || recording) return;
    setState(() => speaking = item['id']);
    try {
      await player.stop();
      await speech.stop();
      try {
        final audio = await widget.api.audio(item['id'] as Object);
        if (!mounted) return;
        if (audio != null && audio.bytes.isNotEmpty) {
          await player.play(BytesSource(audio.bytes, mimeType: audio.mimeType));
          return;
        }
      } catch (_) {
        // Android playback is available when Sarvam is disabled or unavailable.
      }
      if (!mounted) return;
      await speech.setLanguage(hi ? 'hi-IN' : 'en-IN');
      await speech.speak(item['body'] as String);
    } catch (_) {
      if (mounted) setState(() => error = tr('Spoken playback is unavailable.', 'ऑडियो उपलब्ध नहीं है।'));
    } finally {
      if (mounted) setState(() => speaking = null);
    }
  }

  Future<void> settings() async {
    bool reminders = widget.member['reminders'] == 1;
    bool sharing = widget.member['sharing'] == 1;
    final action = await showDialog<String>(context: context, builder: (context) => StatefulBuilder(
      builder: (context, update) => AlertDialog(
        title: Text(tr('Settings', 'सेटिंग्स')),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          SwitchListTile(title: Text(tr('Reminders', 'रिमाइंडर')), value: reminders,
            onChanged: (v) => update(() => reminders = v)),
          SwitchListTile(title: Text(tr('Share summaries', 'सार साझा करें')), value: sharing,
            onChanged: (v) => update(() => sharing = v)),
          TextButton(onPressed: () => Navigator.pop(context, 'signout'), child: Text(tr('Sign out', 'साइन आउट'))),
          TextButton(onPressed: () => Navigator.pop(context, 'leave'), child: Text(tr('Leave Home', 'होम छोड़ें'))),
        ]),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel', 'रद्द करें'))),
          FilledButton(onPressed: () => Navigator.pop(context, 'save'), child: Text(tr('Save', 'सेव करें')))],
      ),
    ));
    if (!mounted || action == null) return;
    if (action == 'leave') {
      final confirm = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
        title: Text(tr('Leave Home and delete your chat?', 'होम छोड़ें और चैट हटाएँ?')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel', 'रद्द करें'))),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(tr('Leave', 'छोड़ें'))),
        ],
      ));
      if (!mounted || confirm != true) return;
    }
    try {
      if (action == 'signout') {
        await widget.onSignOut();
        return;
      }
      await widget.api.call('/membership', method: 'PUT',
        data: {'accept': action != 'leave', 'reminders': reminders, 'sharing': sharing});
      await widget.onChanged();
      if (action == 'save' && reminders) await widget.onNotifications();
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    }
  }

  Widget bubble(Json item) {
    final mine = item['sender'] == 'you';
    final occurrence = item['occurrence_id'];
    final day = item['day'] as String?;
    final addressable = occurrence != null ? item['prompt_target'] != false : day != null;
    final body = item['body'] as String;
    final label = switch (item['kind']) {
      'photo' => tr('Photo', 'फोटो'),
      'voice' => tr('Voice note', 'आवाज़ का संदेश'),
      _ => body,
    };
    final scheme = Theme.of(context).colorScheme;
    final stamp = (item['created'] as String).split('T');
    return Align(alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 12),
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .82),
        decoration: BoxDecoration(
          color: mine ? scheme.primaryContainer : Colors.white,
          border: mine ? null : Border.all(color: scheme.outlineVariant),
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(18),
            topRight: const Radius.circular(18),
            bottomLeft: Radius.circular(mine ? 18 : 5),
            bottomRight: Radius.circular(mine ? 5 : 18),
          ),
        ),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Text(label, style: const TextStyle(fontSize: 18, height: 1.35)),
          Text('${stamp.first} · ${stamp.last.substring(0, 5)}', style: Theme.of(context).textTheme.labelSmall),
          if (!mine)
            Wrap(children: [
              IconButton(
                tooltip: tr('Read aloud', 'सुनें'),
                onPressed: speaking != null || recording ? null : () => speak(item),
                icon: speaking == item['id']
                  ? const SizedBox.square(dimension: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.volume_up_outlined),
              ),
              if (addressable)
                TextButton.icon(
                  onPressed: pending != null || sending || recording || clip != null ? null : () {
                    setState(() {
                      selectedOccurrence = occurrence;
                      selectedDay = occurrence == null ? day : null;
                    });
                    scrollToEnd();
                  },
                  icon: const Icon(Icons.reply_outlined),
                  label: Text(tr('Reply', 'जवाब दें')),
                ),
            ]),
        ]),
      ));
  }

  @override
  Widget build(BuildContext context) {
    final canSend = pending == null && !sending && !recording && clip == null;
    return Scaffold(
      appBar: AppBar(title: Row(mainAxisSize: MainAxisSize.min, children: [
        const RajuMark(size: 34),
        const SizedBox(width: 10),
        Text(tr('Raju', 'राजू')),
      ]), actions: [
        IconButton(onPressed: openRoutines,
          icon: const Icon(Icons.event_note_outlined), tooltip: tr('Care routines', 'देखभाल की दिनचर्या')),
        IconButton(onPressed: settings, icon: const Icon(Icons.settings_outlined), tooltip: tr('Settings', 'सेटिंग्स')),
      ]),
      body: SafeArea(child: Column(children: [
        if (proposedRoutines > 0)
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 6),
            child: Card(color: Theme.of(context).colorScheme.secondaryContainer, child: ListTile(
              leading: const Icon(Icons.event_available_outlined),
              title: Text(tr('Review your care routines', 'अपनी नई दिनचर्या देखें')),
              trailing: const Icon(Icons.chevron_right),
              onTap: openRoutines,
            )),
          ),
        if (!loaded && error == null) const LinearProgressIndicator(),
        Expanded(child: ListView.builder(
          controller: scroll, padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          itemCount: messages.length, itemBuilder: (_, index) => bubble(messages[index]),
        )),
        if (error != null) ListTile(dense: true, title: Text(error!),
          trailing: IconButton(onPressed: () => setState(() => error = null), icon: const Icon(Icons.close))),
        if (selectedDay != null || selectedOccurrence != null)
          ListTile(
            dense: true,
            leading: const Icon(Icons.reply_outlined),
            title: Text(selectedOccurrence != null
              ? tr('Replying to a care check-in', 'देखभाल के सवाल का जवाब')
              : tr('Replying to lunch on $selectedDay', '$selectedDay के भोजन का जवाब')),
            trailing: IconButton(
              tooltip: tr('Clear reply target', 'जवाब हटाएँ'),
              onPressed: () => setState(() { selectedDay = null; selectedOccurrence = null; }),
              icon: const Icon(Icons.close),
            ),
          ),
        if (pending != null)
          ListTile(title: Text(tr('Reply waiting to send', 'जवाब भेजना बाकी है')),
            trailing: Wrap(children: [
              TextButton(onPressed: sending ? null : retry, child: Text(tr('Retry', 'फिर भेजें'))),
              IconButton(tooltip: tr('Discard', 'हटाएँ'), onPressed: sending ? null : () => setState(() => pending = null),
                icon: const Icon(Icons.close)),
            ]))
        else if (clip != null)
          ListTile(title: Text(tr('Voice note ready', 'आवाज़ का संदेश तैयार है')), trailing: Wrap(children: [
            IconButton(tooltip: tr('Listen', 'सुनें'), onPressed: () async {
              try {
                await player.play(DeviceFileSource(clip!));
              } catch (e) {
                if (mounted) setState(() => error = errorText(e));
              }
            }, icon: const Icon(Icons.play_arrow)),
            IconButton(tooltip: tr('Discard', 'हटाएँ'), onPressed: sending ? null : () async {
              await player.stop();
              await discardClip();
              if (mounted) setState(() {});
            }, icon: const Icon(Icons.delete_outline)),
            IconButton(tooltip: tr('Send', 'भेजें'), onPressed: sending ? null : () => send('', kind: 'voice', file: XFile(clip!)),
              icon: const Icon(Icons.send)),
          ]))
        else if (recording)
          ListTile(title: Text(tr('Recording…', 'रिकॉर्ड हो रहा है…')),
            trailing: IconButton(tooltip: tr('Stop recording', 'रिकॉर्डिंग रोकें'), onPressed: toggleRecord,
              icon: const Icon(Icons.stop_circle_outlined)))
        else ...[
          if (selectedOccurrence != null)
            Wrap(spacing: 8, children: [
              ActionChip(label: Text(tr('Done', 'कर लिया')),
                onPressed: canSend ? () => send(tr('Done', 'कर लिया')) : null),
              ActionChip(label: Text(tr('Not yet', 'अभी नहीं')),
                onPressed: canSend ? () => send(tr('Not yet', 'अभी नहीं')) : null),
              ActionChip(label: Text(tr('Skipped', 'नहीं किया')),
                onPressed: canSend ? () => send(tr('Skipped', 'नहीं किया')) : null),
            ])
          else if (selectedDay != null || messages.any((item) => item['day'] != null && item['occurrence_id'] == null))
            Wrap(spacing: 8, children: [
              ActionChip(label: Text(tr('Not yet', 'अभी नहीं')), onPressed: canSend ? () => send(tr('Not yet', 'अभी नहीं')) : null),
              ActionChip(label: Text(tr('Skipped lunch', 'खाना नहीं खाया')),
                onPressed: canSend ? () => send(tr('Skipped lunch', 'खाना नहीं खाया')) : null),
            ]),
          Material(
            color: Colors.white,
            borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
            child: Padding(padding: const EdgeInsets.fromLTRB(6, 8, 6, 10), child: Row(children: [
            PopupMenuButton<ImageSource>(tooltip: tr('Add photo', 'फोटो जोड़ें'), enabled: canSend,
              onSelected: attachment, icon: const Icon(Icons.add_a_photo_outlined),
              itemBuilder: (_) => [
                PopupMenuItem(value: ImageSource.camera, child: Text(tr('Camera', 'कैमरा'))),
                PopupMenuItem(value: ImageSource.gallery, child: Text(tr('Gallery', 'गैलरी'))),
              ]),
            Expanded(child: TextField(controller: text, minLines: 1, maxLines: 3, maxLength: 2000,
              style: const TextStyle(fontSize: 17), decoration: InputDecoration(
                hintText: tr('Message', 'संदेश'), counterText: '', isDense: true))),
            IconButton(tooltip: tr('Record a voice note', 'आवाज़ रिकॉर्ड करें'), onPressed: canSend ? toggleRecord : null,
              icon: const Icon(Icons.mic_none)),
            IconButton.filled(tooltip: tr('Send', 'भेजें'), onPressed: canSend ? () => send(text.text) : null,
              icon: const Icon(Icons.send)),
            ])),
          ),
        ],
      ])),
    );
  }
}
