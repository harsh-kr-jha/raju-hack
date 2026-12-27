import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

import 'api.dart';
import 'care.dart';
import 'goals.dart';
import 'family.dart';
import 'languages.dart';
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
  final composerFocus = FocusNode();
  final scroll = ScrollController();
  final recorder = AudioRecorder();
  final player = AudioPlayer();
  final speech = FlutterTts();
  final picker = ImagePicker();
  final random = Random.secure();
  List<Json> messages = [];
  List<Json> replyTargets = [];
  Timer? poll, recordLimit;
  StreamSubscription<void>? playbackComplete;
  StreamSubscription<Amplitude>? inputLevel;
  bool loading = false, sending = false, recording = false, mediaBusy = false;
  bool loaded = false;
  bool generalReply = false;
  Json preferences = {};
  String? error, clip, selectedDay;
  Object? selectedOccurrence, selectedGoalOccurrence, speaking;
  String? spokenFile;
  int playbackGeneration = 0;
  double? microphonePeak;
  DateTime? lastRoutineRefresh;
  int proposedRoutines = 0;
  Json? pending;

  bool get hi => widget.member['language'] == 'hi';
  String? get familyPhone => widget.member['owner'] as String?;
  String tr(String english, String hindi) => hi ? hindi : english;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    playbackComplete = player.onPlayerComplete.listen((_) => finishReadAloud());
    refresh();
    refreshRoutines();
    loadPreferences();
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
    inputLevel?.cancel();
    playbackComplete?.cancel();
    playbackGeneration++;
    deleteSpokenFile();
    recorder.dispose();
    player.dispose();
    speech.stop();
    discardClip();
    text.dispose();
    composerFocus.dispose();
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
      final targets = ((data['reply_targets'] as List?) ?? []).cast<Json>();
      if (!mounted) return;
      final nearEnd = !scroll.hasClients || scroll.position.extentAfter < 144;
      final changed = messages.isEmpty || fresh.isEmpty || fresh.last['id'] != messages.last['id'];
      final previousId = messages.lastOrNull?['id'] as int?;
      final pendingTranslations = messages.where((item) => item['translation_pending'] == true)
          .map((item) => item['id']).toSet();
      final readLatest = loaded && previousId != null && preferences['read_aloud'] == true &&
          WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed &&
          ModalRoute.of(context)?.isCurrent == true && clip == null && !recording;
      if (!loaded || changed || !sameRows(targets, replyTargets) || !sameRows(fresh, messages)) {
        setState(() { messages = fresh; replyTargets = targets; loaded = true; });
      }
      if (changed && nearEnd) scrollToEnd();
      if (readLatest) {
        final question = fresh.reversed.where((item) =>
            item['sender'] == 'raju' && item['prompt_target'] == true &&
            item['translation_pending'] != true &&
            ((item['id'] as int) > previousId || pendingTranslations.contains(item['id']))).firstOrNull;
        if (question != null) unawaited(speak(question));
      }
    } catch (e) {
      if (mounted && !loaded) setState(() => error = errorText(e));
    } finally {
      loading = false;
    }
  }

  bool sameRows(List<Json> first, List<Json> second) =>
      first.length == second.length &&
      Iterable<int>.generate(first.length).every((index) => mapEquals(first[index], second[index]));

  Json? get currentTarget {
    if (generalReply) return null;
    if (selectedOccurrence != null || selectedDay != null || selectedGoalOccurrence != null) {
      for (final item in replyTargets) {
        if (selectedGoalOccurrence != null && item['goal_occurrence_id'] == selectedGoalOccurrence ||
            selectedOccurrence != null && item['occurrence_id'] == selectedOccurrence ||
            selectedDay != null && item['day'] == selectedDay) return item;
      }
      return {
        'occurrence_id': selectedOccurrence,
        'goal_occurrence_id': selectedGoalOccurrence,
        'day': selectedDay,
        'label': tr('Care check-in', 'देखभाल का सवाल'),
      };
    }
    return null;
  }

  String targetLabel(Json target) {
    if (target['general'] == true) return tr('Chat with Raju', 'राजू से बात करें');
    if (target['day'] != null) return tr('Lunch', 'दोपहर का खाना');
    final due = indiaTime(target['due']);
    final label = target['label'] as String? ?? tr('Care check-in', 'देखभाल का सवाल');
    return due != null ? '$label · $due' : label;
  }

  Future<Json?> chooseReplyTarget() => showModalBottomSheet<Json>(
    context: context,
    builder: (context) => SafeArea(child: ListView(shrinkWrap: true, children: [
      ListTile(title: Text(tr('Which question are you answering?', 'किस सवाल का जवाब दे रहे हैं?'))),
      for (final target in [...replyTargets, const <String, dynamic>{'general': true}])
        ListTile(title: Text(targetLabel(target)), trailing: const Icon(Icons.chevron_right),
          onTap: () => Navigator.pop(context, target)),
    ])),
  );

  Future<void> showChatIdeas() async {
    final ideas = [
      (Icons.restaurant_outlined, tr('What should we cook today?', 'आज क्या बनाएँ?')),
      (Icons.directions_walk_rounded, tr('I went for a walk today.', 'आज थोड़ी सैर हुई।')),
      (Icons.notes_outlined, tr('My bowel movement today was ', 'आज पेट साफ़ होने के बारे में बताना है।')),
      (Icons.medical_services_outlined, tr('Help me make a short note for my doctor.',
        'डॉक्टर के लिए एक छोटा नोट बनाने में मेरी मदद करो।')),
    ];
    final draft = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (sheetContext) => SafeArea(child: ListView(shrinkWrap: true, children: [
        ListTile(title: Text(tr('What’s on your mind?', 'मन में क्या है?'),
          style: Theme.of(sheetContext).textTheme.titleLarge)),
        for (final (icon, idea) in ideas)
          ListTile(leading: Icon(icon), title: Text(idea.trim()),
            onTap: () => Navigator.pop(sheetContext, idea)),
      ])),
    );
    if (!mounted || draft == null || pending != null || sending || recording ||
        clip != null || text.text.trim().isNotEmpty) return;
    setTarget(const {'general': true});
    text.value = TextEditingValue(
      text: draft,
      selection: TextSelection.collapsed(offset: draft.length),
    );
    composerFocus.requestFocus();
  }

  void scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
    });
  }

  Future<void> refreshRoutines() async {
    lastRoutineRefresh = DateTime.now();
    try {
      final data = await Future.wait([
        widget.api.call('/me/routines'), widget.api.call('/me/goals'),
      ]);
      if (!mounted) return;
      final count = [...data.first['routines'] as List, ...data.last['goals'] as List]
          .where((item) => item['state'] == 'proposed').length;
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

  Future<void> openGoals() async {
    await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => ParentGoals(
      api: widget.api, hindi: hi, onNotifications: widget.onNotifications,
      onCareRoutines: openRoutines,
      onCallFamily: familyPhone == null ? null : callFamily,
    )));
    if (mounted) await refreshRoutines();
  }

  Future<void> callFamily() async {
    final phone = familyPhone;
    if (phone == null) return;
    try {
      await const MethodChannel('raju/android').invokeMethod<void>('dial', {'phone': phone});
    } catch (_) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(tr('Could not open the phone app.', 'फ़ोन ऐप नहीं खुल पाया।')),
      ));
    }
  }

  Future<void> loadPreferences() async {
    try {
      final data = await widget.api.call('/me/preferences');
      if (mounted) setState(() => preferences = data['preferences'] as Json);
    } catch (_) {
      // Preferences can still be retried in settings.
    }
  }

  Future<void> openPreferences() async {
    final updated = await Navigator.of(context).push<Json>(MaterialPageRoute(
      builder: (_) => ParentPreferences(api: widget.api, hindi: hi),
    ));
    if (mounted && updated != null) setState(() => preferences = updated);
  }

  void setTarget(Json? target) {
    setState(() {
      selectedDay = target?['day'] as String?;
      selectedOccurrence = target?['occurrence_id'];
      selectedGoalOccurrence = target?['goal_occurrence_id'];
      generalReply = target?['general'] == true;
    });
  }

  Future<void> send(String body, {String kind = 'text', XFile? file, Json? replyTo}) async {
    if (pending != null || sending || recording || (kind == 'text' && body.trim().isEmpty)) return;
    sending = true;
    try {
      final target = replyTo ?? currentTarget;
      final stop = kind == 'text' && {'stop', 'बंद', 'बंद करो'}.contains(body.trim().toLowerCase());
      final general = generalReply || target?['general'] == true || target == null;
      final encoded = file == null ? null : await encode(file);
      if (!mounted) return;
      final id = List.generate(16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
      setState(() {
        pending = {'client_id': id, 'body': body.trim(), 'kind': kind,
          if (!stop && target?['day'] != null) 'day': target!['day'],
          if (!stop && target?['occurrence_id'] != null) 'occurrence_id': target!['occurrence_id'],
          if (!stop && target?['goal_occurrence_id'] != null) 'goal_occurrence_id': target!['goal_occurrence_id'],
          if (!stop && general) 'general': true,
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
      setState(() {
        pending = null;
        selectedDay = null;
        selectedOccurrence = null;
        selectedGoalOccurrence = null;
        generalReply = false;
      });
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
        await inputLevel?.cancel();
        inputLevel = null;
        if (mounted) setState(() {
          recording = false;
          clip = path;
          if (microphonePeak != null && microphonePeak! < -65) {
            error = tr(
              'This recording sounds very quiet. Check the microphone and try again if needed.',
              'आवाज़ बहुत धीमी है। माइक्रोफ़ोन जाँचें और ज़रूरत हो तो फिर बोलें।',
            );
          }
        });
      } else {
        await stopReadAloud();
        if (!await recorder.hasPermission()) {
          throw Exception(tr('Allow microphone access to record.', 'रिकॉर्ड करने के लिए माइक्रोफ़ोन की अनुमति दें।'));
        }
        final temp = await getTemporaryDirectory();
        await recorder.start(const RecordConfig(encoder: AudioEncoder.aacLc, bitRate: 32000,
          sampleRate: 16000, numChannels: 1), path: '${temp.path}/raju-${DateTime.now().microsecondsSinceEpoch}.m4a');
        if (!mounted) return;
        setState(() { recording = true; microphonePeak = null; error = null; });
        inputLevel = recorder.onAmplitudeChanged(const Duration(milliseconds: 300)).listen((level) {
          if (microphonePeak == null || level.current > microphonePeak!) microphonePeak = level.current;
        }, onError: (_) {});
        recordLimit = Timer(const Duration(seconds: 25), toggleRecord);
      }
    } catch (e) {
      await inputLevel?.cancel();
      inputLevel = null;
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

  Future<void> deleteSpokenFile() async {
    final path = spokenFile;
    spokenFile = null;
    if (path != null) {
      try {
        await File(path).delete();
      } on FileSystemException {
        // The cache may already have been cleared.
      }
    }
  }

  void finishReadAloud() {
    if (spokenFile == null) return;
    unawaited(deleteSpokenFile());
    if (mounted) setState(() => speaking = null);
  }

  Future<void> stopReadAloud() async {
    playbackGeneration++;
    if (mounted && speaking != null) setState(() => speaking = null);
    try {
      await player.stop();
      await speech.stop();
    } finally {
      await deleteSpokenFile();
    }
  }

  Future<void> speak(Json item) async {
    if (speaking != null || recording || item['translation_pending'] == true) return;
    final preferred = ChatLanguage.forCode(widget.member['language']);
    final written = ChatLanguage.forCode(item['body_language'] ?? preferred.code);
    final generation = ++playbackGeneration;
    setState(() => speaking = item['id']);
    bool filePlaying = false;
    try {
      await player.stop();
      await speech.stop();
      try {
        final audio = preferred.bulbul && preferred.code == written.code
            ? await widget.api.audio(item['id'] as Object) : null;
        if (!mounted || generation != playbackGeneration) return;
        if (audio != null && audio.bytes.isNotEmpty) {
          final cache = await getTemporaryDirectory();
          final extension = audio.mimeType == 'audio/mpeg' ? 'mp3' : 'wav';
          final file = File('${cache.path}/raju-read-${DateTime.now().microsecondsSinceEpoch}.$extension');
          await file.writeAsBytes(audio.bytes);
          if (!mounted || generation != playbackGeneration) {
            await file.delete();
            return;
          }
          spokenFile = file.path;
          await player.play(DeviceFileSource(file.path, mimeType: audio.mimeType), volume: 1);
          filePlaying = true;
          return;
        }
      } catch (_) {
        if (generation == playbackGeneration) await deleteSpokenFile();
      }
      if (!mounted || generation != playbackGeneration) return;
      final language = written.androidLocale;
      if (await speech.isLanguageAvailable(language) != true) throw StateError('Voice unavailable');
      await speech.awaitSpeakCompletion(true);
      await speech.setLanguage(language);
      if (!mounted || generation != playbackGeneration) return;
      if (await speech.speak(item['body'] as String) != 1) throw StateError('Playback failed');
    } catch (_) {
      if (mounted && generation == playbackGeneration) {
        setState(() => error = tr('Couldn’t play this message. Check the Android voice for ${written.name}.',
          'संदेश नहीं बज पाया। आवाज़ की सेटिंग जाँचकर फिर कोशिश करें।'));
      }
    } finally {
      if (mounted && generation == playbackGeneration && !filePlaying) setState(() => speaking = null);
    }
  }

  Future<void> openMemory() async {
    try {
      final data = await widget.api.call('/me/memory');
      if (!mounted) return;
      final action = await showDialog<Json>(context: context, builder: (context) => AlertDialog(
        title: Text(tr('What Raju remembers', 'राजू को क्या याद है')),
        content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(tr('Let me look back at our chats and remember what matters to you. I use Sarvam to do this.',
            'मुझे हमारी पुरानी बातचीत देखने और आपके लिए ज़रूरी बातें याद रखने दें। इसके लिए मैं Sarvam का इस्तेमाल करता हूँ।')),
          SwitchListTile(
            title: Text(tr('Remember our chats', 'हमारी बातचीत याद रखें')),
            value: data['enabled'] == true,
            onChanged: (enabled) => Navigator.pop(context, <String, dynamic>{'enabled': enabled}),
          ),
          for (final item in data['items'] as List)
            ListTile(title: Text(item['evidence'] as String), trailing: TextButton(
              onPressed: () => Navigator.pop(context, <String, dynamic>{'forget': item['id']}),
              child: Text(tr('Forget', 'भूलें')),
            )),
          if (data['enabled'] == true)
            Text(tr('To correct a detail, tell Raju in chat.', 'कोई बात सुधारने के लिए राजू को चैट में बताएं।')),
        ])),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Done', 'हो गया')))],
      ));
      if (!mounted || action == null) return;
      if (action.containsKey('forget')) {
        await widget.api.call('/me/memory/${action['forget']}', method: 'DELETE');
      } else {
        await widget.api.call('/me/memory', method: 'PUT', data: action);
      }
      if (mounted) await openMemory();
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    }
  }

  String? helpRequestId;

  Future<void> askForHelp() async {
    final action = await showDialog<String>(context: context, builder: (context) => AlertDialog(
      title: Text(tr('Ask for help now', 'अभी मदद माँगें')),
      content: Text(tr('Send an urgent request to your caretaker. You can also call directly.',
        'देखभाल करने वाले को तुरंत संदेश भेजें। आप सीधे फ़ोन भी कर सकते हैं।')),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel', 'रद्द करें'))),
        if (familyPhone != null)
          TextButton(onPressed: () => Navigator.pop(context, 'call'), child: Text(tr('Call', 'फ़ोन करें'))),
        FilledButton(onPressed: () => Navigator.pop(context, 'send'), child: Text(tr('Send request', 'अनुरोध भेजें'))),
      ],
    ));
    if (!mounted || action == null) return;
    if (action == 'call') { await callFamily(); return; }
    final key = helpRequestId ??= DateTime.now().microsecondsSinceEpoch.toString();
    try {
      await widget.api.call('/me/help', method: 'POST', data: {'request_id': key});
      helpRequestId = null;
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
        tr('Help request queued. Call directly if you need to reach your family now.',
          'मदद का अनुरोध दर्ज हुआ। तुरंत संपर्क के लिए सीधे फ़ोन करें।'),
      )));
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    }
  }

  Future<void> settings() async {
    bool reminders = widget.member['reminders'] == 1;
    bool sharing = widget.member['sharing'] == 1;
    final action = await showDialog<String>(context: context, builder: (context) => StatefulBuilder(
      builder: (context, update) => AlertDialog(
        title: Text(tr('Settings', 'सेटिंग्स')),
        content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
          SwitchListTile(title: Text(tr('Reminders', 'रिमाइंडर')), value: reminders,
            onChanged: (v) => update(() => reminders = v)),
          SwitchListTile(title: Text(tr('Share meal and routine updates', 'खाने और दिनचर्या की जानकारी साझा करें')),
            value: sharing,
            onChanged: (v) => update(() => sharing = v)),
          TextButton(onPressed: () => Navigator.pop(context, 'language'),
            child: Text('${tr('Chat language', 'चैट की भाषा')} · ${ChatLanguage.forCode(widget.member['language']).name}')),
          TextButton(onPressed: () => Navigator.pop(context, 'preferences'),
            child: Text(tr('Check-in preferences', 'रिमाइंडर की पसंद'))),
          TextButton(onPressed: () => Navigator.pop(context, 'family'),
            child: Text(tr('Family sharing', 'परिवार के साथ साझा करें'))),
          TextButton(onPressed: () => Navigator.pop(context, 'memory'),
            child: Text(tr('Memory', 'यादें'))),
          TextButton(onPressed: () => Navigator.pop(context, 'signout'), child: Text(tr('Sign out', 'साइन आउट'))),
          TextButton(onPressed: () => Navigator.pop(context, 'leave'), child: Text(tr('Leave Home', 'होम छोड़ें'))),
        ])),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel', 'रद्द करें'))),
          FilledButton(onPressed: () => Navigator.pop(context, 'save'), child: Text(tr('Save', 'सेव करें')))],
      ),
    ));
    if (!mounted || action == null) return;
    if (action == 'language') {
      final current = ChatLanguage.forCode(widget.member['language']).code;
      final selected = await showChatLanguages(context, selected: current);
      if (!mounted || selected == null || selected == current) return;
      try {
        await stopReadAloud();
        await widget.api.call('/me/language', method: 'PUT', data: {'language': selected});
        await widget.onChanged();
        if (mounted) await refresh();
      } catch (e) {
        if (mounted) setState(() => error = errorText(e));
      }
      return;
    }
    if (action == 'family') {
      await Navigator.push(context, MaterialPageRoute(builder: (_) =>
        FamilySharingPage(api: widget.api, hindi: tr('en', 'hi') == 'hi')));
      return;
    }
    if (action == 'memory') {
      await openMemory();
      return;
    }
    if (action == 'preferences') {
      await openPreferences();
      return;
    }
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

  Future<void> keepPrivate(Object id) async {
    final confirm = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
      title: Text(tr('Keep this message private?', 'यह संदेश निजी रखें?')),
      content: Text(tr('Raju will hide this message and its attachment from shared chat and future family summaries.',
        'राजू इस संदेश और इसकी फ़ाइल को साझा चैट और आगे के पारिवारिक सारांश से हटा देगा।')),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel', 'रद्द करें'))),
        FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tr('Keep private', 'निजी रखें'))),
      ],
    ));
    if (confirm != true || !mounted) return;
    try {
      await widget.api.call('/me/family-sharing/private/$id', method: 'PUT');
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    }
  }

  Widget bubble(Json item) {
    final mine = item['sender'] == 'you';
    final occurrence = item['occurrence_id'];
    final goalOccurrence = item['goal_occurrence_id'];
    final day = item['day'] as String?;
    final addressable = occurrence != null || goalOccurrence != null
        ? item['prompt_target'] != false : day != null;
    final body = item['body'] as String;
    final label = switch (item['kind']) {
      'photo' => tr('Photo', 'फोटो'),
      'voice' => tr('Voice note', 'आवाज़ का संदेश'),
      _ => body,
    };
    final scheme = Theme.of(context).colorScheme;
    final stamp = (item['created'] as String).split('T');
    return Align(alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: GestureDetector(onLongPress: mine ? () => keepPrivate(item['id']) : null, child: Container(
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
          Text(label, textDirection: {'ks', 'sd', 'ur'}.contains(item['body_language']) ? TextDirection.rtl : null,
            style: TextStyle(fontSize: preferences['large_text'] == true ? 22 : 18, height: 1.35)),
          if (item['translation_pending'] == true) const Text('Translating…'),
          if (item['translation_pending'] == false) const Text('Showing the original message'),
          if (item['original_body'] is String)
            TextButton(onPressed: () => showDialog<void>(context: context, builder: (context) => AlertDialog(
              title: const Text('Original message'), content: SelectableText(item['original_body'] as String),
              actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
            )), child: const Text('View original')),
          if (mine && item['kind'] == 'voice') ...[
            if (body.isNotEmpty) Text(body),
            if (item['processing'] == 'agent_pending' || item['processing'] == 'pending')
              Text(tr('Listening to your voice note…', 'आपकी आवाज़ सुन रहा हूँ…')),
            if (item['processing'] == 'failed')
              Text(tr('Couldn’t understand this recording', 'यह रिकॉर्डिंग समझ नहीं आई')),
          ],
          Text('${stamp.first} · ${stamp.last.substring(0, 5)}', style: Theme.of(context).textTheme.labelSmall),
          if (!mine)
            Wrap(children: [
              IconButton(
                tooltip: speaking == item['id'] ? tr('Stop playback', 'आवाज़ रोकें') : tr('Read aloud', 'सुनें'),
                onPressed: recording || item['translation_pending'] == true ? null
                    : speaking == item['id'] ? stopReadAloud : speaking != null ? null : () => speak(item),
                icon: speaking == item['id']
                  ? const Icon(Icons.stop_circle_outlined)
                  : const Icon(Icons.volume_up_outlined),
              ),
              if (addressable)
                TextButton.icon(
                  onPressed: pending != null || sending || recording || clip != null ? null : () {
                    setTarget({
                      'occurrence_id': occurrence,
                      'goal_occurrence_id': goalOccurrence,
                      'day': occurrence == null && goalOccurrence == null ? day : null,
                    });
                    scrollToEnd();
                  },
                  icon: const Icon(Icons.reply_outlined),
                  label: Text(tr('Reply', 'जवाब दें')),
                ),
            ]),
        ]),
      )));
  }

  @override
  Widget build(BuildContext context) {
    final canSend = pending == null && !sending && !recording && clip == null;
    final target = currentTarget;
    final latest = messages.isEmpty ? null : messages.last;
    final suggested = replyTargets.length == 1 ? replyTargets.single : null;
    final latestIsCheckIn = latest?['sender'] == 'raju' && latest?['prompt_target'] == true &&
        suggested != null && ['day', 'occurrence_id', 'goal_occurrence_id'].any(
          (key) => suggested[key] != null && suggested[key] == latest?[key],
        );
    final quickTarget = target ?? (!generalReply && latestIsCheckIn ? suggested : null);
    return Scaffold(
      appBar: AppBar(title: Row(mainAxisSize: MainAxisSize.min, children: [
        const RajuMark(size: 34),
        const SizedBox(width: 9),
        Flexible(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tr('Raju', 'राजू'), maxLines: 1, overflow: TextOverflow.ellipsis),
          Text(tr('AI companion', 'एआई साथी'), maxLines: 1, overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.labelMedium?.copyWith(color: rajuMuted)),
        ])),
      ]), actions: [
        IconButton(onPressed: askForHelp, icon: const Icon(Icons.sos),
          tooltip: tr('Ask for help now', 'अभी मदद माँगें')),
        if (familyPhone != null)
          IconButton(onPressed: callFamily,
            icon: const Icon(Icons.phone_outlined), tooltip: tr('Call my family', 'परिवार को फ़ोन करें')),
        IconButton(onPressed: openGoals,
          icon: const Icon(Icons.event_note_outlined), tooltip: tr('Care goals', 'देखभाल के लक्ष्य')),
        IconButton(onPressed: settings, icon: const Icon(Icons.settings_outlined), tooltip: tr('Settings', 'सेटिंग्स')),
      ]),
      body: RajuBackdrop(child: SafeArea(child: Column(children: [
        if (proposedRoutines > 0)
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 6),
            child: Card(color: Theme.of(context).colorScheme.secondaryContainer, child: ListTile(
              leading: const Icon(Icons.event_available_outlined),
              title: Text(tr('New reminders to review', 'नए रिमाइंडर देखें')),
              trailing: const Icon(Icons.chevron_right),
              onTap: openGoals,
            )),
          ),
        if (!loaded && error == null) const LinearProgressIndicator(),
        Expanded(child: ListView.builder(
          controller: scroll, padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          itemCount: messages.length, itemBuilder: (_, index) => bubble(messages[index]),
        )),
        if (error != null) ListTile(dense: true, title: Text(error!),
          trailing: IconButton(onPressed: () => setState(() => error = null), icon: const Icon(Icons.close))),
        if (target == null && !generalReply && replyTargets.isNotEmpty)
          TextButton.icon(
            icon: const Icon(Icons.forum_outlined),
            label: Text(tr('Open check-ins', 'बाकी सवाल')),
            onPressed: canSend ? () async {
              final choice = await chooseReplyTarget();
              if (!mounted || choice == null) return;
              setTarget(choice);
            } : null,
          ),
        if (target != null || generalReply)
          ListTile(
            dense: true,
            leading: const Icon(Icons.reply_outlined),
            title: Text(targetLabel(target ?? const {'general': true})),
            trailing: IconButton(
              tooltip: tr('Change reply target', 'जवाब का सवाल बदलें'),
              onPressed: pending != null || sending || recording ? null : () async {
                final choice = await chooseReplyTarget();
                if (mounted && choice != null) setTarget(choice);
              },
              icon: const Icon(Icons.swap_horiz),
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
            FilledButton.icon(onPressed: sending ? null : () => send('', kind: 'voice', file: XFile(clip!)),
              icon: const Icon(Icons.send), label: Text(tr('Send', 'भेजें'))),
          ]))
        else if (recording)
          ListTile(title: Text(tr('Recording…', 'रिकॉर्ड हो रहा है…')),
            trailing: IconButton(tooltip: tr('Stop recording', 'रिकॉर्डिंग रोकें'), onPressed: toggleRecord,
              icon: const Icon(Icons.stop_circle_outlined)))
        else ...[
          if (quickTarget?['occurrence_id'] != null ||
              quickTarget?['goal_occurrence_id'] != null &&
                  (quickTarget?['kind'] == 'medicine' || quickTarget?['kind'] == 'supplement'))
            Wrap(spacing: 8, children: [
              ActionChip(label: Text(tr('Done', 'कर लिया')),
                onPressed: canSend ? () => send(tr('Done', 'कर लिया'), replyTo: quickTarget) : null),
              ActionChip(label: Text(tr('Not yet', 'अभी नहीं')),
                onPressed: canSend ? () => send(tr('Not yet', 'अभी नहीं'), replyTo: quickTarget) : null),
              ActionChip(label: Text(tr('Skipped', 'नहीं किया')),
                onPressed: canSend ? () => send(tr('Skipped', 'नहीं किया'), replyTo: quickTarget) : null),
            ])
          else if (quickTarget?['day'] != null)
            Wrap(spacing: 8, children: [
              ActionChip(label: Text(tr('Not yet', 'अभी नहीं')), onPressed: canSend ? () => send(tr('Not yet', 'अभी नहीं'), replyTo: quickTarget) : null),
              ActionChip(label: Text(tr('Skipped lunch', 'खाना नहीं खाया')),
                onPressed: canSend ? () => send(tr('Skipped lunch', 'खाना नहीं खाया'), replyTo: quickTarget) : null),
            ]),
          if (target == null && !generalReply)
            ValueListenableBuilder<TextEditingValue>(
              valueListenable: text,
              builder: (context, value, _) => value.text.trim().isNotEmpty
                ? const SizedBox.shrink()
                : TextButton.icon(
                    onPressed: canSend ? showChatIdeas : null,
                    icon: const Icon(Icons.auto_awesome_outlined, size: 17),
                    label: Text(tr('Try asking Raju', 'राजू से पूछकर देखें')),
                  ),
            ),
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
            Expanded(child: TextField(controller: text, focusNode: composerFocus, minLines: 1, maxLines: 3, maxLength: 2000,
              textInputAction: TextInputAction.send,
              onSubmitted: canSend ? (value) => send(value) : null,
              style: TextStyle(fontSize: preferences['large_text'] == true ? 21 : 17), decoration: InputDecoration(
                hintText: tr('Message Raju', 'राजू को लिखें'), counterText: '', isDense: true))),
            const SizedBox(width: 6),
            ValueListenableBuilder<TextEditingValue>(
              valueListenable: text,
              builder: (context, value, child) => value.text.trim().isEmpty
                ? FilledButton.icon(
                    onPressed: canSend ? toggleRecord : null,
                    icon: const Icon(Icons.mic_none),
                    label: Text(tr('Speak', 'बोलें')),
                  )
                : IconButton.filled(
                    tooltip: tr('Send', 'भेजें'),
                    onPressed: canSend ? () => send(value.text) : null,
                    icon: const Icon(Icons.send),
                  ),
            ),
            ])),
          ),
        ],
      ]))),
    );
  }
}
