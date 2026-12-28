import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import 'api.dart';
import 'care.dart';
import 'goals.dart';
import 'family.dart';
import 'languages.dart';
import 'theme.dart';

class CareHome extends StatefulWidget {
  const CareHome({super.key, required this.api, required this.onSignOut, required this.onNotifications});
  final Api api;
  final Future<void> Function() onSignOut, onNotifications;

  @override
  State<CareHome> createState() => _CareHomeState();
}

class _CareHomeState extends State<CareHome> with WidgetsBindingObserver {
  Json? dashboard;
  String? error;
  bool busy = false;
  Timer? timer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    refresh();
    timer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed && !busy) refresh();
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !busy) refresh();
  }

  Future<void> refresh() => run(() async {
    final profile = await widget.api.call('/me?entry=build_home');
    final data = profile['home'] == null ? <String, dynamic>{} : await widget.api.call('/home');
    if (mounted) setState(() => dashboard = data);
  });

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> change(String path, String method, [Json? data]) async {
    await run(() async {
      await widget.api.call(path, method: method, data: data);
      final updated = await widget.api.call('/home');
      if (mounted) setState(() => dashboard = updated);
    });
  }

  Future<void> edit(String kind, [Json? data]) async {
    final result = await Navigator.of(context).push<Json>(MaterialPageRoute(
      builder: (_) => HomeForm(kind: kind, data: data ?? {}),
    ));
    if (!mounted || result == null) return;
    switch (kind) {
      case 'Home':
        await change('/home', 'PUT', result);
      case 'Parent':
        await change('/home/invites', 'POST', result);
      case 'Schedule':
        await change('/home/members/${Uri.encodeComponent(data!['phone'] as String)}', 'PUT', result);
    }
  }

  Future<void> shareApp([Json? parent]) async {
    const channel = MethodChannel('raju/android');
    final source = await channel.invokeMethod<String>('installedApk');
    if (source == null) throw Exception('The Raju APK is unavailable.');
    final cache = await getTemporaryDirectory();
    final apk = await File(source).copy('${cache.path}/Raju.apk');
    await Share.shareXFiles([XFile(apk.path, mimeType: 'application/vnd.android.package-archive')],
      text: parent == null
        ? 'Meet Raju, an AI companion you can chat with anytime. Install Raju and choose Enter into a Home if your family has invited you.'
        : 'I invited you to our Raju home. Install Raju, tap Enter into a Home, and sign in with ${parent['phone']}.');
  }

  Future<void> openCare(Json entry) async {
    await Navigator.of(context).push<void>(MaterialPageRoute(
      builder: (_) => ConditionScreen(api: widget.api, parent: entry),
    ));
    if (mounted) await refresh();
  }

  Future<void> openGoals(Json entry) async {
    await Navigator.of(context).push<void>(MaterialPageRoute(
      builder: (_) => GoalSetup(
        api: widget.api, parent: entry, onCarePlan: () => openCare(entry),
      ),
    ));
    if (mounted) await refresh();
  }

  Future<void> cancelInvite(Json entry) async {
    final cancel = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
      title: const Text('Cancel invitation?'),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Keep')),
        TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Cancel invitation')),
      ],
    ));
    if (mounted && cancel == true) {
      await change('/home/invites/${Uri.encodeComponent(entry['phone'] as String)}', 'DELETE');
    }
  }

  Widget results(List<dynamic> rows) => Column(children: [
    for (final row in rows)
      ListTile(title: Text(row['name'] as String),
        subtitle: Text(switch (row['status']) {
          'ate' => 'Reported lunch${(row['foods'] as List).isEmpty ? '' : ' · ${(row['foods'] as List).join(', ')}'}',
          'no reply' => 'No reply yet',
          'not yet' => 'Hasn’t eaten yet',
          'skipped' => 'Reported skipping lunch',
          'failed' => 'Reply needs another try',
          'pending' => 'Processing reply',
          _ => 'Lunch unconfirmed',
        })),
  ]);

  String careResult(Json entry) {
    final status = careStatus(entry['status']);
    final due = entry['due'] as String?;
    if (due == null || due.length < 16) return status;
    return "${due.substring(11, 16)} IST · $status";
  }

  @override
  Widget build(BuildContext context) {
    final home = dashboard?['home'] as Json?;
    final members = dashboard?['members'] as List? ?? [];
    final today = dashboard?['today'] as List? ?? [];
    final digest = dashboard?['digest'] as List? ?? [];
    final care = dashboard?['care_today'] as List? ?? [];
    final goals = dashboard?['goals_today'] as List? ?? [];
    final urgent = dashboard?['incidents'] as List? ?? [];
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Row(mainAxisSize: MainAxisSize.min, children: [
        RajuMark(size: 34), SizedBox(width: 10), Text('Family home'),
      ]), actions: [
        IconButton(tooltip: 'Sign out', onPressed: busy ? null : () => run(widget.onSignOut),
          icon: const Icon(Icons.logout)),
      ]),
      body: RajuBackdrop(child: SafeArea(child: RefreshIndicator(onRefresh: refresh, child: ListView(
        physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.all(20),
        children: [
          if (busy) const LinearProgressIndicator(),
          if (error != null) ListTile(title: Text(error!), trailing: TextButton(onPressed: refresh, child: const Text('Retry'))),
          for (final item in urgent)
            Card(color: theme.colorScheme.errorContainer, child: Column(children: [
              ListTile(leading: const Icon(Icons.warning_amber_rounded),
                title: Text("${item['name']} · Urgent update"),
                subtitle: Text(item['origin'] == 'serious_event'
                  ? 'A serious concern was reported in chat.' : 'Requested help.')),
              Wrap(spacing: 8, children: [
                TextButton(onPressed: () => run(() => const MethodChannel('raju/android').invokeMethod<void>('dial', {'phone': item['phone']})),
                  child: const Text('Call now')),
                if (item['state'] == 'open')
                  TextButton(onPressed: busy ? null : () => change('/home/incidents/${item['id']}/acknowledge', 'POST'),
                    child: const Text('Acknowledge')),
                if (item['state'] == 'acknowledged')
                  TextButton(onPressed: busy ? null : () => change('/home/incidents/${item['id']}/resolve', 'POST'),
                    child: const Text('Resolve')),
              ]),
            ])),
          if (dashboard != null && home == null)
            FrostedPanel(child: Padding(
              padding: const EdgeInsets.all(20),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text('Create your family home', style: theme.textTheme.headlineSmall?.copyWith(
                  color: rajuInk, fontWeight: FontWeight.w700)),
                const SizedBox(height: 8),
                const Text('Give your home a name, then invite your parents using their mobile numbers.'),
                const SizedBox(height: 18),
                FilledButton.icon(
                  onPressed: busy ? null : () => edit('Home'),
                  icon: const Icon(Icons.home_outlined),
                  label: const Text('Create home'),
                ),
              ]),
            )),
          if (home != null) ...[
            FrostedPanel(child: Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 10, 14),
              child: Row(children: [
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(home['name'] as String, style: theme.textTheme.headlineMedium?.copyWith(
                    color: rajuInk, fontWeight: FontWeight.w800, letterSpacing: -.6)),
                  const SizedBox(height: 6),
                  Text('Evening updates at ${home['digest']} IST'),
                ])),
                IconButton(tooltip: 'Edit Home', onPressed: busy ? null : () => edit('Home', home),
                  icon: const Icon(Icons.edit_outlined)),
              ]),
            )),
            const SizedBox(height: 22),
            Text('Parents', style: theme.textTheme.titleLarge),
            const SizedBox(height: 10),
            if (members.isEmpty) const Padding(
              padding: EdgeInsets.only(bottom: 12),
              child: Text('Add each parent using the mobile number they’ll use to sign in.'),
            ),
            for (final entry in members.cast<Json>())
              Card(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                ListTile(
                  leading: CircleAvatar(
                    backgroundColor: theme.colorScheme.primaryContainer,
                    foregroundColor: theme.colorScheme.onPrimaryContainer,
                    child: const Icon(Icons.person_outline),
                  ),
                  title: Text(entry['name'] as String),
                  subtitle: Text("${entry['state'] == 'invited' ? 'Invited' : 'Joined'} · ${entry['paused'] == 1 ? 'Paused' : "Lunch at ${entry['lunch']} IST"}"),
                  onTap: busy ? null : () => openGoals(entry),
                  trailing: PopupMenuButton<String>(
                    tooltip: 'Parent options', enabled: !busy,
                    onSelected: (option) {
                      switch (option) {
                        case 'summary':
                          Navigator.push(context, MaterialPageRoute(builder: (_) => FamilyReportPage(api: widget.api, parent: entry)));
                        case 'chat':
                          Navigator.push(context, MaterialPageRoute(builder: (_) => SharedChatPage(api: widget.api, parent: entry)));
                        case 'goals': openGoals(entry);
                        case 'care': openCare(entry);
                        case 'schedule': edit('Schedule', entry);
                        case 'cancel': cancelInvite(entry);
                      }
                    },
                    itemBuilder: (_) => [
                      if (entry['state'] == 'active' && entry['share_chat'] == 1)
                        const PopupMenuItem(value: 'chat', child: Text('Read shared chat')),
                      if (entry['state'] == 'active')
                        const PopupMenuItem(value: 'summary', child: Text('Read summary')),
                      const PopupMenuItem(value: 'goals', child: Text('Care goals')),
                      const PopupMenuItem(value: 'care', child: Text('Care plan')),
                      const PopupMenuItem(value: 'schedule', child: Text('Lunch schedule')),
                      if (entry['state'] == 'invited')
                        const PopupMenuItem(value: 'cancel', child: Text('Cancel invitation')),
                    ],
                  ),
                ),
                if (entry['state'] == 'invited')
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                    child: OutlinedButton.icon(
                      onPressed: busy ? null : () => run(() => shareApp(entry)),
                      icon: const Icon(Icons.share_outlined),
                      label: const Text('Share invitation'),
                    ),
                  ),
              ])),
            FilledButton.icon(onPressed: busy ? null : () => edit('Parent'), icon: const Icon(Icons.person_add_alt),
              label: const Text('Add parent')),
            const SizedBox(height: 8),
            OutlinedButton.icon(onPressed: busy ? null : () => run(shareApp),
              icon: const Icon(Icons.share_outlined), label: const Text('Share Raju')),
            if (goals.isNotEmpty) ...[
              const SizedBox(height: 20),
              Text('Shared goal updates', style: theme.textTheme.titleLarge),
              const SizedBox(height: 8),
              for (final goal in goals.cast<Json>()) GoalSummary(goal: goal),
            ],
            if (care.isNotEmpty || today.isNotEmpty || digest.isNotEmpty) ...[
              const SizedBox(height: 20),
              Text('What they’ve shared', style: theme.textTheme.titleLarge),
              const SizedBox(height: 8),
            ],
            if (care.isNotEmpty)
              Card(child: Column(children: [
                for (final entry in care.cast<Json>()) ListTile(
                  leading: const Icon(Icons.fact_check_outlined),
                  title: Text("${entry['name']} · ${entry['label']}"),
                  subtitle: Text(careResult(entry)),
                ),
              ])),
            if (today.isNotEmpty || digest.isNotEmpty)
              Card(child: results(digest.isNotEmpty ? digest : today)),
            if (apkUrl.isNotEmpty)
              TextButton(onPressed: () => Share.share('Install Raju: $apkUrl'),
                child: const Text('Share download link')),
            if (!demo)
              TextButton(onPressed: busy ? null : () => run(widget.onNotifications), child: const Text('Enable evening alerts')),
          ],
          const SizedBox(height: 16),
          const LanguageOverview(),
        ],
      )))),
    );
  }
}

class HomeForm extends StatefulWidget {
  const HomeForm({super.key, required this.kind, required this.data});
  final String kind;
  final Json data;
  @override
  State<HomeForm> createState() => _HomeFormState();
}

class _HomeFormState extends State<HomeForm> {
  final form = GlobalKey<FormState>();
  late final TextEditingController name, phone, relationship;
  late String time, language;
  late bool paused;

  @override
  void initState() {
    super.initState();
    final data = widget.data;
    name = TextEditingController(text: widget.kind == 'Schedule' ? null : data['name'] as String?);
    phone = TextEditingController();
    relationship = TextEditingController();
    time = widget.kind == 'Home' ? data['digest'] as String? ?? '20:00' : data['lunch'] as String? ?? '13:00';
    language = 'hi';
    paused = data['paused'] == 1;
  }

  @override
  void dispose() {
    name.dispose(); phone.dispose(); relationship.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final kind = widget.kind;
    return Scaffold(
      appBar: AppBar(title: Text(kind == 'Parent' ? 'Add parent' : kind == 'Schedule' ? 'Lunch schedule' : 'Family Home')),
      body: SafeArea(child: Form(key: form, child: ListView(padding: const EdgeInsets.all(20), children: [
        if (kind != 'Schedule')
          TextFormField(controller: name, maxLength: 80,
            decoration: InputDecoration(labelText: kind == 'Home' ? 'Home name' : 'Parent’s name'),
            validator: (value) => value!.trim().isEmpty ? 'Enter a name' : null),
        if (kind == 'Parent') ...[
          TextFormField(controller: phone, keyboardType: TextInputType.phone,
            decoration: InputDecoration(labelText: demo ? 'Demo phone number (+1555…)' : 'Mobile number (+91)'),
            validator: (value) => RegExp(r'^\+[1-9][0-9]{7,14}$').hasMatch(phoneNumber(value!)) ? null : 'Enter a mobile number'),
          const SizedBox(height: 12),
          TextField(controller: relationship, maxLength: 40, decoration: const InputDecoration(labelText: 'Relationship')),
          ListTile(contentPadding: EdgeInsets.zero, title: const Text('Chat language'),
            subtitle: Text(ChatLanguage.forCode(language).label), trailing: const Icon(Icons.chevron_right),
            onTap: () async {
              final selected = await showChatLanguages(context, selected: language);
              if (mounted && selected != null) setState(() => language = selected);
            }),
        ],
        ListTile(contentPadding: EdgeInsets.zero,
          title: Text(kind == 'Home' ? 'Evening update' : 'Lunch reminder'),
          subtitle: Text('$time IST'), trailing: const Icon(Icons.schedule),
          onTap: () async {
            final parts = time.split(':').map(int.parse).toList();
            final picked = await showTimePicker(context: context, initialTime: TimeOfDay(hour: parts[0], minute: parts[1]));
            if (mounted && picked != null) setState(() => time = '${picked.hour.toString().padLeft(2, '0')}:${picked.minute.toString().padLeft(2, '0')}');
          }),
        if (kind == 'Schedule')
          SwitchListTile(value: paused, title: const Text('Pause lunch check-ins'), onChanged: (value) => setState(() => paused = value)),
        FilledButton(onPressed: () {
          if (!form.currentState!.validate()) return;
          Navigator.pop(context, switch (kind) {
            'Home' => {'name': name.text.trim(), 'digest': time},
            'Parent' => {'name': name.text.trim(), 'phone': phoneNumber(phone.text),
              'relationship': relationship.text.trim(), 'language': language, 'lunch': time},
            _ => {'lunch': time, 'paused': paused},
          });
        }, child: Text(kind == 'Parent' ? 'Add parent'
          : kind == 'Home' && widget.data.isEmpty ? 'Create home' : 'Save')),
      ]))),
    );
  }
}
