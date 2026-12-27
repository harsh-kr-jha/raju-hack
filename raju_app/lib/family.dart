import 'dart:async';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';

import 'api.dart';
import 'wellbeing.dart';

class FamilyReportPage extends StatefulWidget {
  const FamilyReportPage({super.key, required this.api, required this.parent});
  final Api api;
  final Json parent;

  @override
  State<FamilyReportPage> createState() => _FamilyReportPageState();
}

class _FamilyReportPageState extends State<FamilyReportPage> {
  final question = TextEditingController();
  String period = 'week';
  Json? data;
  List<dynamic>? answer;
  final List<dynamic> older = [];
  String? error;
  bool loading = false;
  Timer? poll;
  String get path => '/home/members/${Uri.encodeComponent(widget.parent['phone'] as String)}/summaries';

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    poll?.cancel();
    question.dispose();
    super.dispose();
  }

  Future<void> load({bool update = false}) async {
    if (loading) return;
    if (update) older.clear();
    poll?.cancel();
    setState(() { loading = true; error = null; });
    try {
      final result = update
          ? await widget.api.call('$path/refresh', method: 'POST', data: {'period': period})
          : await widget.api.call('$path/latest?period=$period');
      if (!mounted) return;
      setState(() => data = result);
      if (result['queued'] == true) {
        poll = Timer(const Duration(seconds: 4), () => load());
      }
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> loadOlder(int offset) async {
    if (loading) return;
    setState(() => loading = true);
    try {
      final result = await widget.api.call('$path/latest?period=$period&offset=$offset');
      if (mounted) setState(() => older.addAll((result['report'] as Json?)?['timeline'] as List? ?? []));
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> ask() async {
    if (question.text.trim().isEmpty || loading) return;
    poll?.cancel();
    setState(() { loading = true; error = null; });
    try {
      final result = await widget.api.call('$path/ask', method: 'POST',
          data: {'period': period, 'question': question.text.trim()});
      if (mounted) setState(() => answer = result['evidence'] as List);
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Widget fact(dynamic item) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(item['detail'] as String),
    subtitle: Text('${item['at'].toString().split('T').first} · ${item['status']}'),
  );

  @override
  Widget build(BuildContext context) {
    final report = data?['report'] as Json?;
    final dashboard = report?['dashboard'] as Json?;
    final timeline = [...(report?['timeline'] as List? ?? []), ...older];
    final parentName = widget.parent['name'] as String;
    return Scaffold(
      backgroundColor: wellbeingPaper,
      appBar: AppBar(backgroundColor: wellbeingPaper, surfaceTintColor: Colors.transparent,
        title: const Text('Wellbeing'), actions: [
          IconButton(tooltip: 'Update now', onPressed: loading ? null : () => load(update: true),
            icon: const Icon(Icons.refresh_rounded)),
        ]),
      body: SafeArea(child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 26), children: [
        if (loading) const LinearProgressIndicator(minHeight: 2),
        if (error != null) ListTile(title: Text(error!), trailing: TextButton(
          onPressed: loading ? null : () => load(), child: const Text('Retry'))),
        Text(parentName, style: const TextStyle(color: Color(0xFF2F332A), fontSize: 33,
          height: 1.12, fontWeight: FontWeight.w800, letterSpacing: -1.2)),
        if (data?['enabled'] == false)
          const Padding(padding: EdgeInsets.only(top: 14),
            child: Text('Ask the parent to turn on Detailed summaries in Chat summaries and urgent alerts.')),
        if (data?['enabled'] == true) ...[
          const SizedBox(height: 9),
          Wrap(spacing: 6, children: [
            for (final (value, label) in [('today','Today'), ('week','7 days'), ('month','30 days'), ('all','All time')])
              ChoiceChip(
                label: Text(label),
                labelPadding: const EdgeInsets.symmetric(horizontal: 1),
                showCheckmark: false,
                selected: period == value,
                selectedColor: const Color(0xFFE5EBDD),
                side: const BorderSide(color: Color(0xFFE9DDCF)),
                backgroundColor: const Color(0xFFFFFCF6),
                onSelected: loading ? null : (_) {
                  if (period == value) return;
                  setState(() { period = value; answer = null; data = {...data!, 'report': null}; });
                  load(update: true);
                },
              ),
          ]),
          const SizedBox(height: 8),
          if (report?['partial'] == true)
            Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(data?['analysis_available'] == false
              ? 'Shared messages are waiting for analysis. Sarvam is disabled.'
              : 'Some reports are still being processed.',
              style: const TextStyle(color: Color(0xFF656455), fontSize: 12))),
          if (dashboard != null) WellbeingSections(stats: dashboard, goals: report?['goals'] as List? ?? []),
          const SizedBox(height: 18),
          Card(color: const Color(0xFFFFFCF6), elevation: 0, margin: EdgeInsets.zero,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20),
              side: const BorderSide(color: Color(0xFFECE0D2))),
            child: ExpansionTile(
              shape: const Border(),
              collapsedShape: const Border(),
              leading: const Icon(Icons.history_rounded),
              title: const Text('Conversation timeline', style: TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text('${report?['total_events'] ?? 0} shared observations'),
              childrenPadding: const EdgeInsets.fromLTRB(15, 0, 15, 12),
              children: [
                ...timeline.map(fact),
                if (timeline.length < (report?['total_events'] as int? ?? 0))
                  TextButton(onPressed: loading ? null : () => loadOlder(timeline.length),
                    child: const Text('Load older updates')),
                TextField(controller: question, maxLength: 300,
                  decoration: const InputDecoration(labelText: 'Search shared history')),
                TextButton(onPressed: loading ? null : ask, child: const Text('Find relevant updates')),
                if (answer != null && answer!.isEmpty) const Text('No matching shared reports.'),
                if (answer != null) ...answer!.map(fact),
              ],
            )),
        ],
      ])),
    );
  }

}

class FamilySharingPage extends StatefulWidget {
  const FamilySharingPage({super.key, required this.api, required this.hindi});
  final Api api;
  final bool hindi;

  @override
  State<FamilySharingPage> createState() => _FamilySharingPageState();
}

class _FamilySharingPageState extends State<FamilySharingPage> {
  Json? data;
  bool detailed = false;
  bool shareChat = false;
  bool urgent = false;
  bool history = false;
  bool busy = false;
  String? error;
  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() => run(() async {
    final result = await widget.api.call('/me/family-sharing');
    if (!mounted) return;
    setState(() {
      data = result;
      detailed = result['detailed'] == true;
      shareChat = result['share_chat'] == true;
      urgent = result['urgent'] == true;
    });
  });

  Future<void> run(Future<void> Function() work) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try {
      await work();
    } catch (e) {
      if (mounted) setState(() => error = e is IOException
        ? tr('Couldn’t reach Raju. Try again.', 'राजू से संपर्क नहीं हो पाया। फिर कोशिश करें।')
        : errorText(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tr('Family sharing', 'परिवार के साथ साझा करें'))),
    body: ListView(padding: const EdgeInsets.all(20), children: [
      if (busy) const LinearProgressIndicator(),
      if (error != null) Text(error!),
      if (data == null && !busy)
        TextButton(onPressed: load, child: Text(tr('Retry', 'फिर कोशिश करें'))),
      if (data != null) ...[
        Text(tr('Caretaker · ${data!['recipient']}', 'देखभाल करने वाले · ${data!['recipient']}')),
        SwitchListTile(
          title: Text(tr('Share full chat and attachments', 'पूरी चैट और फ़ाइलें साझा करें')),
          subtitle: Text(tr(
            'Share the conversation and new photos and voice notes with your caretaker.',
            'अपनी बातचीत और नई फ़ोटो और आवाज़ के संदेश देखभाल करने वाले के साथ साझा करें।')),
          value: shareChat, onChanged: busy ? null : (value) => setState(() => shareChat = value)),
        SwitchListTile(title: Text(tr('Detailed summaries', 'विस्तृत सारांश')),
          subtitle: Text(tr('Allow Raju to use Sarvam to summarize your chats, including everyday conversations.',
            'रोज़मर्रा की बातचीत समेत आपकी चैट का सार बनाने के लिए राजू Sarvam का इस्तेमाल कर सकता है।')),
          value: detailed, onChanged: busy ? null : (value) => setState(() => detailed = value)),
        if (detailed)
          SwitchListTile(title: Text(tr('Include earlier chats', 'पुरानी चैट शामिल करें')),
            value: history, onChanged: busy ? null : (value) => setState(() => history = value)),
        SwitchListTile(title: Text(tr('Urgent alerts from chat', 'चैट से ज़रूरी अलर्ट')),
          subtitle: Text(tr('Allow Raju to notify your caretaker when you ask them to call right away.',
            'तुरंत फ़ोन करने के अनुरोध पर राजू देखभाल करने वाले को सूचित कर सकता है।')),
          value: urgent, onChanged: busy ? null : (value) => setState(() => urgent = value)),
        FilledButton(onPressed: busy ? null : () => run(() async {
          await widget.api.call('/me/family-sharing', method: 'PUT',
            data: {'detailed': detailed, 'urgent': urgent, 'include_history': detailed && history,
              if (shareChat != data!['share_chat']) 'share_chat': shareChat});
          if (mounted) Navigator.pop(context);
        }), child: Text(tr('Save', 'सेव करें'))),
        for (final item in data!['incidents'] as List)
          ListTile(
            title: Text('${item['created'].toString().split('+').first.replaceFirst('T', ' ')}'),
            subtitle: Text('${item['state']} · ${item['delivery']}'),
            trailing: ['open', 'acknowledged'].contains(item['state'])
              ? TextButton(onPressed: busy ? null : () async {
                  await run(() async {
                    await widget.api.call('/me/help/${item['id']}/withdraw', method: 'POST');
                  });
                  if (mounted && error == null) await load();
                }, child: Text(tr('Withdraw', 'वापस लें'))) : null,
          ),
      ],
    ]),
  );
}

class SharedChatPage extends StatefulWidget {
  const SharedChatPage({super.key, required this.api, required this.parent});
  final Api api;
  final Json parent;

  @override
  State<SharedChatPage> createState() => _SharedChatPageState();
}

class _SharedChatPageState extends State<SharedChatPage> {
  final messages = <Json>[];
  bool loading = false, hasOlder = false, openingAttachment = false;
  String? error;
  String get path => '/home/members/${Uri.encodeComponent(widget.parent['phone'] as String)}/chat';

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load({bool older = false}) async {
    if (loading) return;
    setState(() { loading = true; error = null; });
    try {
      final result = await widget.api.call(older ? '$path?before=${messages.last['id']}' : path);
      if (!mounted) return;
      setState(() {
        if (!older) messages.clear();
        messages.addAll((result['messages'] as List).cast<Json>());
        hasOlder = result['has_older'] == true;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        messages.clear();
        hasOlder = false;
        error = errorText(e);
      });
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> openAttachment(Json message) async {
    if (openingAttachment) return;
    setState(() { openingAttachment = true; error = null; });
    try {
      final bytes = await widget.api.sharedAttachment('$path/${message['id']}/attachment');
      if (!mounted) return;
      if (message['kind'] == 'photo') {
        await showDialog<void>(context: context, builder: (context) => AlertDialog(
          title: const Text('Shared photo'),
          content: InteractiveViewer(child: Image.memory(bytes,
            errorBuilder: (_, error, stackTrace) => const Text('This photo could not be opened.'))),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
        ));
      } else {
        final player = AudioPlayer();
        try {
          await player.play(BytesSource(bytes, mimeType: 'audio/mp4'));
          if (!mounted) return;
          await showDialog<void>(context: context, builder: (context) => AlertDialog(
            title: const Text('Voice note'),
            content: StreamBuilder<PlayerState>(
              stream: player.onPlayerStateChanged,
              initialData: player.state,
              builder: (context, snapshot) => Text(snapshot.data == PlayerState.completed
                ? 'Playback finished' : 'Playing recording'),
            ),
            actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
          ));
        } finally {
          await player.dispose();
        }
      }
    } catch (e) {
      if (!mounted) return;
      await load();
      if (mounted && error == null) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => openingAttachment = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text('${widget.parent['name']} · Shared chat')),
    body: RefreshIndicator(
      onRefresh: load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          if (loading) const LinearProgressIndicator(),
          if (error != null) ListTile(title: Text(error!),
            trailing: TextButton(onPressed: load, child: const Text('Retry'))),
          if (!loading && error == null && messages.isEmpty)
            const Text('No shared messages yet.'),
          for (final message in messages)
            Card(child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(message['sender'] == 'you' ? widget.parent['name'] as String : 'Raju',
                  style: Theme.of(context).textTheme.titleSmall),
                Text((message['created'] as String).split('.').first.split('+').first.replaceFirst('T', ' '),
                  style: Theme.of(context).textTheme.labelSmall),
                if ((message['body'] as String).isNotEmpty) SelectableText(message['body'] as String),
                if (message['has_attachment'] == 1)
                  TextButton.icon(
                    onPressed: openingAttachment ? null : () => openAttachment(message),
                    icon: Icon(message['kind'] == 'photo' ? Icons.image_outlined : Icons.play_arrow),
                    label: Text(message['kind'] == 'photo' ? 'View photo' : 'Play voice note'),
                  )
                else if (message['kind'] != 'text')
                  Text(message['kind'] == 'photo' ? 'Photo unavailable' : 'Recording unavailable'),
              ]),
            )),
          if (hasOlder)
            TextButton(onPressed: loading ? null : () => load(older: true), child: const Text('Older messages')),
        ],
      ),
    ),
  );
}
