import 'package:flutter/material.dart';

import 'api.dart';
import 'care.dart' show routineState;

const goalKinds = ['meal', 'medicine', 'supplement', 'physical', 'mood', 'change'];

String goalKindLabel(Object? kind, {bool hindi = false}) => switch (kind) {
  'meal' => hindi ? 'भोजन' : 'Meals',
  'medicine' => hindi ? 'दवा' : 'Medicine',
  'supplement' => hindi ? 'सप्लीमेंट' : 'Supplements',
  'physical' => hindi ? 'शारीरिक हाल' : 'Physical wellbeing',
  'mood' => hindi ? 'मन का हाल' : 'Mood',
  'change' => hindi ? 'सेहत में बदलाव' : 'Unexpected changes',
  _ => hindi ? 'देखभाल' : 'Care',
};

IconData goalKindIcon(Object? kind) => switch (kind) {
  'meal' => Icons.restaurant_outlined,
  'medicine' || 'supplement' => Icons.medication_outlined,
  'physical' => Icons.favorite_border,
  'mood' => Icons.sentiment_satisfied_outlined,
  'change' => Icons.notifications_none_outlined,
  _ => Icons.task_alt,
};

String? indiaTime(Object? value) {
  final date = switch (value) {
    final String timestamp => DateTime.tryParse(timestamp),
    final int seconds => DateTime.fromMillisecondsSinceEpoch(seconds * 1000, isUtc: true),
    _ => null,
  };
  if (date == null) return null;
  final india = date.toUtc().add(const Duration(hours: 5, minutes: 30));
  return '${india.hour.toString().padLeft(2, '0')}:${india.minute.toString().padLeft(2, '0')} IST';
}

String goalResult(Object? status) => switch (status) {
  'reported' || 'done' || 'ate' => 'Self-reported',
  'not_yet' || 'not yet' => 'Not yet',
  'no_reply' || 'no reply' || 'unanswered' => 'Unanswered',
  'scheduled' => 'Scheduled',
  'waiting' => 'Waiting for a reply',
  'no data' || 'no_data' || 'not scheduled yet' => 'No shared result yet',
  'declined' || 'skipped' => 'Declined',
  'unclear' => 'Needs clarification',
  'pending' => 'Processing reply',
  'missed' => 'Missed reminder',
  'failed' => 'Reply needs another try',
  null => 'No shared result',
  _ => 'Check-in recorded',
};

Widget goalIcon(BuildContext context, Object? kind) {
  final colors = Theme.of(context).colorScheme;
  return CircleAvatar(
    backgroundColor: colors.primaryContainer,
    foregroundColor: colors.onPrimaryContainer,
    child: Icon(goalKindIcon(kind)),
  );
}

class GoalSummary extends StatelessWidget {
  const GoalSummary({super.key, required this.goal});
  final Json goal;

  @override
  Widget build(BuildContext context) {
    final result = goalResult(goal['status']);
    final next = indiaTime(goal['next_at']);
    final suggestion = goal['suggestion'] as String?;
    final summary = goal['detail'] as String?;
    final date = goal['as_of'] as String?;
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          ListTile(
            leading: goalIcon(context, goal['kind']),
            title: Text(goal['label'] as String? ?? goalKindLabel(goal['kind'])),
            subtitle: Text([
              if (goal['name'] is String) goal['name'] as String,
              result,
              if (date != null) date,
            ].join(' · ')),
          ),
          if (summary != null && summary.isNotEmpty)
            Padding(padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4), child: Text(summary)),
          if (next != null || suggestion != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (next != null) Text('Next check-in • $next'),
                if (suggestion != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text('On your next call, you could ask “$suggestion”'),
                  ),
              ]),
            ),
        ]),
      ),
    );
  }
}

class GoalSetup extends StatefulWidget {
  const GoalSetup({
    super.key, required this.api, required this.parent, required this.onCarePlan,
  });

  final Api api;
  final Json parent;
  final VoidCallback onCarePlan;

  @override
  State<GoalSetup> createState() => _GoalSetupState();
}

class _GoalSetupState extends State<GoalSetup> {
  List<Json>? goals;
  bool loading = false;
  String? message;

  String get path =>
      '/home/members/${Uri.encodeComponent(widget.parent['phone'] as String)}/goals';

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> run(Future<void> Function() action) async {
    if (loading) return;
    setState(() { loading = true; message = null; });
    try {
      await action();
    } catch (e) {
      message = errorText(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> load() async {
    goals = ((await widget.api.call(path))['goals'] as List).cast<Json>();
  }

  Future<void> refresh() => run(load);

  Future<void> suggest() async {
    await Navigator.of(context).push<void>(MaterialPageRoute(
      builder: (_) => GoalNotePage(api: widget.api, path: path, parentName: widget.parent['name'] as String),
    ));
    if (mounted) await refresh();
  }

  Future<void> edit([Json? goal]) async {
    final saved = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => GoalForm(
        goal: goal,
        onSave: (data) async {
          if (goal == null) {
            await widget.api.call(path, method: 'POST', data: data);
          } else {
            await widget.api.call('/home/goals/${goal['id']}', method: 'PUT', data: data);
          }
        },
      ),
    ));
    if (mounted && saved == true) await refresh();
  }

  Future<void> pause(Json goal) => run(() async {
    await widget.api.call('/home/goals/${goal['id']}/pause', method: 'POST');
    await load();
  });

  @override
  Widget build(BuildContext context) {
    final name = widget.parent['name'] as String;
    return Scaffold(
      appBar: AppBar(title: Text('$name’s goals')),
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(20),
            children: [
              FilledButton.icon(onPressed: loading || goals == null ? null : suggest,
                icon: const Icon(Icons.add), label: const Text('Add a goal')),
              TextButton(onPressed: loading ? null : () => edit(), child: const Text('Set up manually')),
              const SizedBox(height: 12),
              if (loading) const LinearProgressIndicator(),
              if (message != null) ListTile(
                title: Text(message!), trailing: TextButton(onPressed: refresh, child: const Text('Retry')),
              ),
              if (goals?.isEmpty ?? false)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 12),
                  child: Text('Tell Raju what’s going on. Review the goals it suggests before sending them to your parent.'),
                ),
              for (final goal in goals ?? const <Json>[])
                _goalCard(goal),
              OutlinedButton.icon(
                onPressed: widget.onCarePlan,
                icon: const Icon(Icons.event_note_outlined),
                label: const Text('Existing care plan'),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _goalCard(Json goal) {
    final state = goal['state'];
    final title = goal['label'] as String? ?? goalKindLabel(goal['kind']);
    return Card(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      ListTile(
        leading: goalIcon(context, goal['kind']),
        title: Text(title),
        subtitle: Text('${goalKindLabel(goal['kind'])} · ${routineState(state)}'),
      ),
      Padding(
        padding: const EdgeInsets.only(left: 12, right: 12, bottom: 6),
        child: Wrap(spacing: 8, children: [
          TextButton.icon(onPressed: loading ? null : () => edit(goal),
            icon: const Icon(Icons.edit_outlined), label: const Text('Edit goal')),
          if (state == 'active' || state == 'proposed')
            TextButton.icon(
              onPressed: loading ? null : () => pause(goal),
              icon: const Icon(Icons.pause_circle_outline),
              label: const Text('Pause'),
            ),
        ]),
      ),
    ]));
  }
}

class GoalNotePage extends StatefulWidget {
  const GoalNotePage({super.key, required this.api, required this.path, required this.parentName});

  final Api api;
  final String path, parentName;

  @override
  State<GoalNotePage> createState() => _GoalNotePageState();
}

class _GoalNotePageState extends State<GoalNotePage> {
  final note = TextEditingController();
  List<Json>? drafts;
  bool loading = false;
  String? error;

  @override
  void dispose() {
    note.dispose();
    super.dispose();
  }

  Future<void> suggest() async {
    if (loading || note.text.trim().isEmpty) return;
    FocusScope.of(context).unfocus();
    setState(() { loading = true; error = null; drafts = null; });
    try {
      final result = await widget.api.call('${widget.path}/suggest', method: 'POST', data: {'note': note.text.trim()});
      if (mounted) setState(() => drafts = (result['drafts'] as List).cast<Json>());
    } catch (e) {
      if (mounted) setState(() => error = errorText(e));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> review(Json draft) async {
    final saved = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => GoalForm(goal: draft, onSave: (data) async {
        await widget.api.call(widget.path, method: 'POST', data: data);
      }),
    ));
    if (!mounted || saved != true) return;
    setState(() => drafts!.remove(draft));
    if (drafts!.isEmpty) Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text('A goal for ${widget.parentName}')),
    body: SafeArea(child: ListView(padding: const EdgeInsets.all(20), children: [
      Text('What’s going on?', style: Theme.of(context).textTheme.titleLarge),
      const SizedBox(height: 8),
      TextField(controller: note, enabled: !loading, minLines: 3, maxLines: 6, maxLength: 1200,
        textCapitalization: TextCapitalization.sentences,
        decoration: const InputDecoration(
          hintText: 'Mum has been constipated and has an existing evening isabgol routine.',
          alignLabelWithHint: true,
        )),
      const Text('Raju may send this note to Sarvam to suggest a goal.'),
      const SizedBox(height: 12),
      ValueListenableBuilder<TextEditingValue>(
        valueListenable: note,
        builder: (context, value, child) => FilledButton(
          onPressed: loading || value.text.trim().isEmpty ? null : suggest,
          child: const Text('Get suggestions'),
        ),
      ),
      if (loading) const LinearProgressIndicator(),
      if (error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(error!)),
      if (drafts?.isEmpty ?? false)
        const Padding(padding: EdgeInsets.only(top: 16),
          child: Text('Tell Raju a little more about the concern or the existing routine.')),
      for (final draft in drafts ?? const <Json>[])
        Card(child: ListTile(
          leading: goalIcon(context, draft['kind']),
          title: Text(draft['label'] as String),
          subtitle: Text(draft['same_type_exists'] == true
            ? 'A goal of this type already exists'
            : draft['action'] == 'remind' ? 'Remind using approved instructions' : 'Track with a check-in'),
          trailing: const Icon(Icons.chevron_right),
          onTap: loading ? null : () => review(draft),
        )),
    ])),
  );
}

Future<String?> pickGoalTime(BuildContext context, String fallback, String label) async {
  final parts = fallback.split(':').map(int.parse).toList();
  final selected = await showTimePicker(
    context: context,
    helpText: label,
    initialTime: TimeOfDay(hour: parts.first, minute: parts.last),
  );
  if (selected == null) return null;
  return '${selected.hour.toString().padLeft(2, '0')}:${selected.minute.toString().padLeft(2, '0')}';
}

class GoalForm extends StatefulWidget {
  const GoalForm({super.key, this.goal, required this.onSave});

  final Json? goal;
  final Future<void> Function(Json) onSave;

  @override
  State<GoalForm> createState() => _GoalFormState();
}

class _GoalFormState extends State<GoalForm> {
  final form = GlobalKey<FormState>();
  late final TextEditingController label, instructions, source, followUp;
  late final List<String> times;
  late String kind;
  late String? start, end, quietStart, quietEnd;
  late bool requestSharing, allowImportant, followUpEnabled, quietEnabled;
  late int maxChecks;
  bool saving = false;
  String? error;

  bool get fixed => kind == 'medicine' || kind == 'supplement';
  bool get wellbeing => {'physical', 'mood', 'change'}.contains(kind);

  @override
  void initState() {
    super.initState();
    final goal = widget.goal ?? {};
    kind = goal['kind'] as String? ?? 'meal';
    label = TextEditingController(text: goal['label'] as String?);
    instructions = TextEditingController(text: goal['instructions'] as String?);
    source = TextEditingController(text: goal['source'] as String?);
    followUp = TextEditingController(text: goal['follow_up_minutes']?.toString());
    times = ((goal['times'] as List?) ?? []).cast<String>().toList();
    start = goal['window_start'] as String?;
    end = goal['window_end'] as String?;
    quietStart = goal['quiet_start'] as String?;
    quietEnd = goal['quiet_end'] as String?;
    quietEnabled = quietStart != null && quietEnd != null;
    requestSharing = goal['share_requested'] == true;
    allowImportant = goal['updates'] == 'important';
    followUpEnabled = goal['follow_up_minutes'] != null;
    maxChecks = goal['max_checks'] as int? ?? 1;
  }

  @override
  void dispose() {
    label.dispose();
    instructions.dispose();
    source.dispose();
    followUp.dispose();
    super.dispose();
  }

  Future<void> addTime() async {
    final selected = await pickGoalTime(context, '19:00', 'Approved reminder time');
    if (!mounted || selected == null) return;
    setState(() {
      if (!times.contains(selected)) times.add(selected);
      times.sort();
    });
  }

  Future<void> save() async {
    if (!form.currentState!.validate()) return;
    String? problem;
    if (fixed && times.isEmpty) {
      problem = 'Add at least one approved reminder time.';
    } else if (!fixed && (start == null || end == null || start!.compareTo(end!) >= 0)) {
      problem = 'Choose a start time earlier than the end time.';
    } else if (!fixed && quietEnabled &&
        (quietStart == null || quietEnd == null || quietStart == quietEnd)) {
      problem = 'Choose two different times for quiet hours.';
    }
    if (problem != null) {
      setState(() => error = problem);
      return;
    }

    setState(() { saving = true; error = null; });
    try {
      await widget.onSave({
        'kind': kind,
        'label': label.text.trim(),
        'instructions': instructions.text.trim(),
        'source': fixed ? source.text.trim() : '',
        'times': fixed ? times : <String>[],
        'window_start': fixed ? null : start,
        'window_end': fixed ? null : end,
        'quiet_start': !fixed && quietEnabled ? quietStart : null,
        'quiet_end': !fixed && quietEnabled ? quietEnd : null,
        'max_checks': fixed ? 1 : maxChecks,
        'follow_up_minutes': followUpEnabled ? int.parse(followUp.text.trim()) : null,
        'share_requested': requestSharing,
        'updates': requestSharing && wellbeing && allowImportant ? 'important' : 'digest',
        if (widget.goal?['revision'] != null) 'revision': widget.goal!['revision'],
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() { error = errorText(e); saving = false; });
    }
  }

  Widget timeField(String name, String? value, String fallback, ValueChanged<String> update) =>
      ListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(name),
        trailing: Text(value ?? 'Choose time', style: TextStyle(color: Theme.of(context).colorScheme.primary)),
        onTap: saving ? null : () async {
          final selected = await pickGoalTime(context, value ?? fallback, name);
          if (mounted && selected != null) setState(() => update(selected));
        },
      );

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.titleMedium;
    return Scaffold(
      appBar: AppBar(title: Text(widget.goal?['action'] != null
        ? 'Review suggested goal'
        : widget.goal == null ? 'New goal' : 'Edit goal')),
      body: SafeArea(child: Form(key: form, child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          DropdownButtonFormField<String>(
            initialValue: kind,
            decoration: const InputDecoration(labelText: 'Goal type'),
            items: [for (final option in goalKinds)
              DropdownMenuItem(value: option, child: Text(goalKindLabel(option)))],
            onChanged: saving ? null : (value) => setState(() { kind = value!; error = null; }),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: label,
            maxLength: 80,
            textCapitalization: TextCapitalization.sentences,
            decoration: const InputDecoration(labelText: 'Goal name'),
            validator: (value) => value!.trim().isEmpty ? 'Enter a name for this goal.' : null,
          ),
          const SizedBox(height: 8),
          TextFormField(
            controller: instructions,
            minLines: 2,
            maxLines: 5,
            maxLength: 800,
            textCapitalization: TextCapitalization.sentences,
            decoration: InputDecoration(
              labelText: fixed ? 'Approved instructions' : 'What to check (optional)',
              helperText: fixed ? 'Use the instructions already given for this parent.' : null,
              helperMaxLines: 2,
              alignLabelWithHint: true,
            ),
            validator: (value) => fixed && value!.trim().isEmpty ? 'Enter the approved instructions.' : null,
          ),
          if (fixed) ...[
            const SizedBox(height: 8),
            TextFormField(
              controller: source,
              maxLength: 800,
              decoration: const InputDecoration(labelText: 'Instruction source', hintText: 'e.g. the current prescription label'),
              validator: (value) => value!.trim().isEmpty ? 'Enter where the instructions came from.' : null,
            ),
            const SizedBox(height: 8),
            Text('Approved times in IST', style: style),
            Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
              for (final time in times)
                InputChip(label: Text(time), onDeleted: saving ? null : () => setState(() => times.remove(time))),
              TextButton.icon(
                onPressed: times.length >= 3 || saving ? null : addTime,
                icon: const Icon(Icons.add), label: const Text('Add time'),
              ),
            ]),
          ] else ...[
            const SizedBox(height: 8),
            Text('Daily check-in window in IST', style: style),
            timeField('From', start, '13:00', (value) => start = value),
            timeField('Until', end, '15:00', (value) => end = value),
            DropdownButtonFormField<int>(
              initialValue: maxChecks,
              decoration: const InputDecoration(labelText: 'Questions per day, up to'),
              items: [for (final limit in [1, 2, 3]) DropdownMenuItem(value: limit, child: Text('$limit'))],
              onChanged: saving ? null : (value) => setState(() => maxChecks = value!),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Quiet hours'),
              subtitle: const Text('Raju avoids asking during these hours.'),
              value: quietEnabled,
              onChanged: saving ? null : (value) => setState(() => quietEnabled = value),
            ),
            if (quietEnabled) ...[
              timeField('Quiet hours begin', quietStart, '21:00', (value) => quietStart = value),
              timeField('Quiet hours end', quietEnd, '08:00', (value) => quietEnd = value),
            ],
          ],
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Follow up once'),
            subtitle: Text(fixed ? 'Ask whether it already happened.' : 'Ask again after silence or a “not yet” reply.'),
            value: followUpEnabled,
            onChanged: saving ? null : (value) => setState(() => followUpEnabled = value),
          ),
          if (followUpEnabled)
            TextFormField(
              controller: followUp,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Wait time in minutes'),
              validator: (value) {
                final minutes = int.tryParse(value!.trim());
                return minutes == null || minutes < 5 || minutes > 120 ? 'Enter 5 to 120 minutes.' : null;
              },
            ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Ask to share results with family'),
            value: requestSharing,
            onChanged: saving ? null : (value) => setState(() => requestSharing = value),
          ),
          if (requestSharing && wellbeing)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Offer a direct help request'),
              subtitle: const Text('Your parent can ask you to get in touch.'),
              value: allowImportant,
              onChanged: saving ? null : (value) => setState(() => allowImportant = value),
            ),
          if (error != null)
            Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Text(error!)),
          if (saving) const LinearProgressIndicator(),
          FilledButton(onPressed: saving ? null : save, child: const Text('Send for approval')),
        ],
      ))),
    );
  }
}

class ParentGoals extends StatefulWidget {
  const ParentGoals({
    super.key, required this.api, required this.hindi, required this.onNotifications,
    required this.onCareRoutines, this.onCallFamily,
  });

  final Api api;
  final bool hindi;
  final Future<void> Function() onNotifications;
  final VoidCallback onCareRoutines;
  final VoidCallback? onCallFamily;

  @override
  State<ParentGoals> createState() => _ParentGoalsState();
}

class _ParentGoalsState extends State<ParentGoals> {
  List<Json>? goals;
  bool loading = false;
  String? message;

  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> run(Future<void> Function() action) async {
    if (loading) return;
    setState(() { loading = true; message = null; });
    try {
      await action();
    } catch (e) {
      message = errorText(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> load() async {
    goals = ((await widget.api.call('/me/goals'))['goals'] as List).cast<Json>();
  }

  Future<void> refresh() => run(load);

  Future<void> decide(Json goal, bool accept, bool sharing) => run(() async {
    await widget.api.call('/me/goals/${goal['id']}', method: 'PUT', data: {
      'accept': accept, 'sharing': sharing, 'revision': goal['revision'],
    });
    await load();
    if (accept && goal['state'] == 'proposed' && mounted) await widget.onNotifications();
  });

  Future<void> requestHelp(Json goal) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(tr('Ask your caretaker to contact you?', 'देखभाल करने वाले को आपसे बात करने के लिए कहें?')),
        content: Text(tr(
          'Raju will send a request to your caretaker. Your chat stays private.',
          'राजू आपके देखभाल करने वाले को अनुरोध भेजेगा। आपकी चैट निजी रहेगी।',
        )),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel', 'रद्द करें'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tr('Send request', 'अनुरोध भेजें'))),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    await run(() async {
      await widget.api.call('/me/goals/${goal['id']}/help', method: 'POST');
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('Requested contact.', 'अनुरोध भेज दिया गया।'))),
      );
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tr('Care goals', 'देखभाल के लक्ष्य'))),
    body: SafeArea(child: RefreshIndicator(
      onRefresh: refresh,
      child: ListView(
        padding: const EdgeInsets.all(20),
        physics: const AlwaysScrollableScrollPhysics(),
        children: [
          if (widget.onCallFamily != null) ...[
            OutlinedButton.icon(
              onPressed: widget.onCallFamily,
              icon: const Icon(Icons.phone_outlined),
              label: Text(tr('Call my family', 'परिवार को फ़ोन करें')),
            ),
            const SizedBox(height: 12),
          ],
          if (loading) const LinearProgressIndicator(),
          if (message != null) ListTile(
            title: Text(message!), trailing: TextButton(onPressed: refresh, child: Text(tr('Retry', 'फिर से देखें'))),
          ),
          if (goals?.isEmpty ?? false)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(tr('No goals to review yet.', 'अभी कोई लक्ष्य नहीं है।')),
            ),
          for (final goal in goals ?? const <Json>[])
            _ParentGoalCard(
              key: ValueKey('${goal['id']}-${goal['revision']}-${goal['state']}-${goal['sharing']}'),
              goal: goal,
              hindi: widget.hindi,
              loading: loading,
              onDecision: (accept, sharing) => decide(goal, accept, sharing),
              onHelp: () => requestHelp(goal),
            ),
          if (!demo && (goals?.any((goal) => goal['state'] == 'active') ?? false))
            TextButton.icon(
              onPressed: loading ? null : () => run(widget.onNotifications),
              icon: const Icon(Icons.notifications_outlined),
              label: Text(tr('Enable notifications', 'सूचनाएँ चालू करें')),
            ),
          OutlinedButton.icon(
            onPressed: widget.onCareRoutines,
            icon: const Icon(Icons.event_note_outlined),
            label: Text(tr('Existing care routines', 'पुरानी देखभाल की दिनचर्या')),
          ),
        ],
      ),
    )),
  );
}

class _ParentGoalCard extends StatefulWidget {
  const _ParentGoalCard({
    super.key, required this.goal, required this.hindi,
    required this.loading, required this.onDecision, required this.onHelp,
  });

  final Json goal;
  final bool hindi, loading;
  final void Function(bool, bool) onDecision;
  final VoidCallback onHelp;

  @override
  State<_ParentGoalCard> createState() => _ParentGoalCardState();
}

class _ParentGoalCardState extends State<_ParentGoalCard> {
  late bool sharing;

  @override
  void initState() {
    super.initState();
    sharing = widget.goal['sharing'] == true;
  }

  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  Widget build(BuildContext context) {
    final goal = widget.goal;
    final state = goal['state'];
    final kind = goal['kind'];
    final fixed = kind == 'medicine' || kind == 'supplement';
    final allowed = goal['share_requested'] == true;
    final askedForContact = goal['updates'] == 'important';
    final canRequestContact = state == 'active' && goal['sharing'] == true && askedForContact &&
        (kind == 'physical' || kind == 'mood' || kind == 'change');
    final instruction = goal['instructions'] as String? ?? '';
    final label = goal['label'] == goalKindLabel(kind)
        ? goalKindLabel(kind, hindi: widget.hindi)
        : goal['label'] as String;
    final times = (goal['times'] as List? ?? const []).join(' · ');
    final window = '${goal['window_start']}–${goal['window_end']} IST';
    return Card(child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        ListTile(
          leading: goalIcon(context, kind),
          title: Text(label),
          subtitle: Text([
            routineState(state, hindi: widget.hindi),
          ].join(' · ')),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(fixed ? '$times IST' : window),
            if (!fixed) Text(tr(
              'Up to ${goal['max_checks']} daily check-ins.',
              'रोज़ अधिकतम ${goal['max_checks']} बार पूछा जाएगा।',
            )),
            if (goal['quiet_start'] != null)
              Text(tr(
                'Quiet hours ${goal['quiet_start']}–${goal['quiet_end']} IST',
                'शांत समय ${goal['quiet_start']}–${goal['quiet_end']} IST',
              )),
            if (goal['follow_up_minutes'] case final int minutes)
              Text(tr(
                'One follow-up after $minutes minutes.',
                '$minutes मिनट बाद एक बार फिर पूछा जाएगा।',
              )),
            if (fixed && instruction.isNotEmpty)
              Padding(padding: const EdgeInsets.only(top: 8), child: Text(instruction)),
            if (!fixed && instruction.isNotEmpty)
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text(tr('What your family suggested', 'परिवार ने क्या सुझाया')),
                children: [Align(alignment: Alignment.centerLeft, child: Text(instruction))],
              ),
            if (fixed)
              Text(tr('Source • ${goal['source']}', 'स्रोत • ${goal['source']}')),
            if (state == 'proposed')
              Padding(padding: const EdgeInsets.only(top: 8), child: Text(tr(
                'Raju may use Sarvam to understand your reply. You decide whether to share results.',
                'राजू आपका जवाब समझने के लिए Sarvam का इस्तेमाल कर सकता है। नतीजे साझा करना आपके हाथ में है।',
              ))),
            if ((state == 'proposed' || state == 'active') && allowed)
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(tr('Share results with my family', 'नतीजे परिवार से साझा करें')),
                subtitle: Text(tr(
                  'Your family sees the check-in status. Your messages and recordings stay private.',
                  'परिवार पूछताछ की स्थिति देख सकता है। आपके संदेश और रिकॉर्डिंग निजी रहती हैं।',
                )),
                value: sharing,
                onChanged: widget.loading ? null : (value) => setState(() => sharing = value),
              ),
            Wrap(spacing: 10, runSpacing: 6, children: [
              if (state == 'proposed' || state == 'active' && allowed)
                FilledButton(
                  onPressed: widget.loading ? null : () => widget.onDecision(true, allowed && sharing),
                  child: Text(state == 'proposed' ? tr('Accept', 'मंज़ूर करें') : tr('Save sharing', 'सेव करें')),
                ),
              if (state == 'proposed' || state == 'active')
                TextButton(
                  onPressed: widget.loading ? null : () => widget.onDecision(false, false),
                  child: Text(state == 'proposed' ? tr('Decline', 'अस्वीकार करें') : tr('Stop goal', 'बंद करें')),
                ),
              if (canRequestContact)
                OutlinedButton.icon(
                  onPressed: widget.loading ? null : widget.onHelp,
                  icon: const Icon(Icons.phone_outlined), label: Text(tr('Ask family to contact me', 'परिवार से संपर्क करने को कहें')),
                ),
            ]),
          ]),
        ),
      ]),
    ));
  }
}

class ParentPreferences extends StatefulWidget {
  const ParentPreferences({super.key, required this.api, required this.hindi});

  final Api api;
  final bool hindi;

  @override
  State<ParentPreferences> createState() => _ParentPreferencesState();
}

class _ParentPreferencesState extends State<ParentPreferences> {
  Json? preferences;
  bool busy = false;
  String? error;

  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> run(Future<void> Function() job) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try {
      await job();
    } catch (e) {
      error = errorText(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> load() => run(() async {
    preferences = (await widget.api.call('/me/preferences'))['preferences'] as Json;
  });

  Future<void> save() => run(() async {
    final data = await widget.api.call('/me/preferences', method: 'PATCH', data: preferences);
    if (mounted) Navigator.pop(context, data['preferences']);
  });

  void setValue(String key, Object? value) => setState(() => preferences![key] = value);

  Future<void> changeTime(String key, String name, String fallback) async {
    final selected = await pickGoalTime(context, preferences?[key] as String? ?? fallback, name);
    if (mounted && selected != null) setValue(key, selected);
  }

  Widget timePair(String label, String start, String end, String defaultStart, String defaultEnd) {
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(label, style: Theme.of(context).textTheme.titleMedium),
      for (final (key, name, fallback) in [
        (start, tr('From', 'से'), defaultStart),
        (end, tr('Until', 'तक'), defaultEnd),
      ])
        ListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(name),
          trailing: Text(preferences?[key] as String? ?? tr('Choose', 'चुनें')),
          onTap: busy ? null : () => changeTime(key, '$label · $name', fallback),
        ),
      if (preferences?[start] != null || preferences?[end] != null)
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton(
            onPressed: busy ? null : () => setState(() {
              preferences![start] = null;
              preferences![end] = null;
            }),
            child: Text(tr('Clear', 'हटाएँ')),
          ),
        ),
    ]);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tr('Check-in preferences', 'रिमाइंडर की पसंद'))),
    body: SafeArea(child: ListView(padding: const EdgeInsets.all(20), children: [
      if (busy) const LinearProgressIndicator(),
      if (error != null) ListTile(
        title: Text(error!),
        trailing: preferences == null
            ? TextButton(onPressed: load, child: Text(tr('Retry', 'फिर से देखें')))
            : null,
      ),
      if (preferences != null) ...[
        timePair(tr('Preferred check-in hours (IST)', 'बात करने का पसंदीदा समय (IST)'),
          'window_start', 'window_end', '09:00', '19:00'),
        const SizedBox(height: 12),
        timePair(tr('Quiet hours (IST)', 'शांत समय (IST)'), 'quiet_start', 'quiet_end', '21:00', '08:00'),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(tr('Larger chat text', 'चैट में बड़े अक्षर')),
          value: preferences!['large_text'] == true,
          onChanged: busy ? null : (value) => setValue('large_text', value),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(tr('Read new questions aloud', 'नए सवाल बोलकर सुनाएँ')),
          subtitle: Text(tr('Plays when the chat is open.', 'चैट खुली होने पर सुनाई देगा।')),
          value: preferences!['read_aloud'] == true,
          onChanged: busy ? null : (value) => setValue('read_aloud', value),
        ),
        const SizedBox(height: 10),
        FilledButton(onPressed: busy ? null : save, child: Text(tr('Save', 'सेव करें'))),
      ],
    ])),
  );
}
