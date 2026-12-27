import 'package:flutter/material.dart';

import 'api.dart';
import 'theme.dart';

String routineState(Object? state, {bool hindi = false}) => switch (state) {
  'draft' => 'Draft',
  'proposed' => hindi ? 'आपकी मंज़ूरी बाकी है' : 'Awaiting approval',
  'active' => hindi ? 'चालू' : 'Active',
  'paused' => hindi ? 'रोका गया' : 'Paused',
  'declined' => hindi ? 'अस्वीकार किया' : 'Declined',
  _ => '',
};

String careStatus(Object? status) => switch (status) {
  'done' => 'Confirmed',
  'not yet' => 'Not yet',
  'declined' => 'Declined',
  'no reply' => 'No reply yet',
  'pending' => 'Processing reply',
  'failed' => 'Reply needs another try',
  _ => 'Unclear reply',
};

String routineTimes(Json routine) =>
    ((routine['times'] as List?) ?? const []).join(' · ');

class ConditionScreen extends StatefulWidget {
  const ConditionScreen({super.key, required this.api, required this.parent});
  final Api api;
  final Json parent;

  @override
  State<ConditionScreen> createState() => _ConditionScreenState();
}

class _ConditionScreenState extends State<ConditionScreen> {
  List<Json>? conditions;
  String? error;
  bool busy = false;

  String get path =>
      '/home/members/${Uri.encodeComponent(widget.parent['phone'] as String)}/conditions';

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh() => run(() async {
    conditions = ((await widget.api.call(path))['conditions'] as List).cast<Json>();
  });

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
    } catch (e) {
      error = errorText(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> addCondition() async {
    final data = await Navigator.of(context).push<Json>(
      MaterialPageRoute(builder: (_) => const _ConditionForm()),
    );
    if (!mounted || data == null) return;
    await run(() async {
      final response = await widget.api.call(path, method: 'POST', data: data);
      final condition = response['condition'] as Json;
      conditions = [...(conditions ?? []), condition];
      final drafts = (condition['routines'] as List).cast<Json>();
      if (drafts.isNotEmpty && mounted) {
        final checked = await Navigator.of(context).push<Json>(
          MaterialPageRoute(builder: (_) => _RoutineForm(routine: drafts.first)),
        );
        if (checked != null && mounted) {
          await widget.api.call('/home/routines/${drafts.first['id']}', method: 'PUT', data: checked);
          conditions = ((await widget.api.call(path))['conditions'] as List).cast<Json>();
        }
      }
    });
  }

  Future<void> revise(Json routine) async {
    final data = await Navigator.of(context).push<Json>(
      MaterialPageRoute(builder: (_) => _RoutineForm(routine: routine)),
    );
    if (!mounted || data == null) return;
    await update('/home/routines/${routine['id']}', 'PUT', data);
  }

  Future<void> update(String endpoint, String method, [Json? data]) =>
      run(() async {
        await widget.api.call(endpoint, method: method, data: data);
        conditions = ((await widget.api.call(path))['conditions'] as List).cast<Json>();
      });

  @override
  Widget build(BuildContext context) {
    final name = widget.parent['name'];
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Care plan')),
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(20),
            children: [
              Text(name as String, style: theme.textTheme.headlineMedium),
              const SizedBox(height: 8),
              const RajuNote('Tell me what to remind your parent about. They choose which routines to start.'),
              FilledButton.icon(
                onPressed: busy || conditions == null ? null : addCondition,
                icon: const Icon(Icons.add),
                label: const Text('Add condition'),
              ),
              if (busy) const LinearProgressIndicator(),
              if (error != null) ListTile(
                title: Text(error!),
                trailing: TextButton(onPressed: refresh, child: const Text('Reload')),
              ),
              if (conditions?.isEmpty ?? false) const Padding(
                padding: EdgeInsets.symmetric(vertical: 24),
                child: Text('No conditions added yet.'),
              ),
              for (final condition in conditions ?? const <Json>[])
                _conditionCard(condition),
            ],
          ),
        ),
      ),
    );
  }

  Widget _conditionCard(Json condition) {
    final theme = Theme.of(context);
    final routines = (condition['routines'] as List).cast<Json>();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(condition['title'] as String, style: theme.textTheme.titleLarge),
          const SizedBox(height: 4),
          Text(condition['note'] as String),
          for (final routine in routines) ...[
            const Divider(height: 24),
            _routineCard(routine),
          ],
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: busy ? null : () => update(
                '/home/conditions/${condition['id']}/suggest', 'POST'),
              icon: const Icon(Icons.add_task_outlined),
              label: const Text('Draft another routine'),
            ),
          ),
        ]),
      ),
    );
  }

  Widget _routineCard(Json routine) {
    final state = routine['state'];
    final times = routineTimes(routine);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(routine['label'] as String, style: Theme.of(context).textTheme.titleMedium),
      Text([routineState(state), if (times.isNotEmpty) '$times IST'].join(' · ')),
      if (routine['review_reason'] case final String reason)
        Padding(padding: const EdgeInsets.only(top: 6), child: Text(reason)),
      Wrap(spacing: 8, children: [
        TextButton.icon(
          onPressed: busy ? null : () => revise(routine),
          icon: Icon(state == 'draft' ? Icons.edit_note : Icons.edit_outlined),
          label: Text(state == 'draft' ? 'Review draft' : 'Edit routine'),
        ),
        if (state == 'active' || state == 'proposed')
          TextButton.icon(
            onPressed: busy ? null : () => update('/home/routines/${routine['id']}/pause', 'POST'),
            icon: const Icon(Icons.pause_circle_outline),
            label: const Text('Pause'),
          ),
      ]),
    ]);
  }
}

class _ConditionForm extends StatefulWidget {
  const _ConditionForm();

  @override
  State<_ConditionForm> createState() => _ConditionFormState();
}

class _ConditionFormState extends State<_ConditionForm> {
  final form = GlobalKey<FormState>();
  final title = TextEditingController();
  final note = TextEditingController();

  @override
  void dispose() {
    title.dispose();
    note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Add condition')),
    body: SafeArea(
      child: Form(
        key: form,
        child: ListView(padding: const EdgeInsets.all(20), children: [
          TextFormField(
            controller: title,
            maxLength: 80,
            textCapitalization: TextCapitalization.sentences,
            decoration: const InputDecoration(labelText: 'Condition name'),
            validator: (value) => value!.trim().isEmpty ? 'Enter a name' : null,
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: note,
            minLines: 4,
            maxLines: 8,
            maxLength: 1200,
            textCapitalization: TextCapitalization.sentences,
            decoration: const InputDecoration(
              labelText: 'What should Raju check?',
              alignLabelWithHint: true,
              hintText: 'Remind Mum about her evening routine and ask if she did it.',
            ),
            validator: (value) => value!.trim().isEmpty ? 'Add care instructions' : null,
          ),
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Text('When live assistance is enabled, Raju sends this note to Sarvam to draft the routine.'),
          ),
          FilledButton(
            onPressed: () {
              if (form.currentState!.validate()) {
                Navigator.pop(context, {'title': title.text.trim(), 'note': note.text.trim()});
              }
            },
            child: const Text('Save and draft routine'),
          ),
        ]),
      ),
    ),
  );
}

class _RoutineForm extends StatefulWidget {
  const _RoutineForm({required this.routine});
  final Json routine;

  @override
  State<_RoutineForm> createState() => _RoutineFormState();
}

class _RoutineFormState extends State<_RoutineForm> {
  final form = GlobalKey<FormState>();
  late final TextEditingController label, prompt, question, followUp;
  late final List<String> times;
  late bool sharing, followUpEnabled, askConfirmation;
  bool missingTime = false;

  @override
  void initState() {
    super.initState();
    final routine = widget.routine;
    label = TextEditingController(text: routine['label'] as String?);
    prompt = TextEditingController(text: routine['prompt'] as String?);
    question = TextEditingController(text: routine['question'] as String?);
    askConfirmation = question.text.isNotEmpty || (routine['prompt'] as String?)?.isEmpty == true;
    times = ((routine['times'] as List?) ?? []).cast<String>().toList();
    followUpEnabled = routine['follow_up_minutes'] != null;
    followUp = TextEditingController(text: routine['follow_up_minutes']?.toString() ?? '');
    sharing = routine['share_summary'] == true;
  }

  @override
  void dispose() {
    label.dispose();
    prompt.dispose();
    question.dispose();
    followUp.dispose();
    super.dispose();
  }

  Future<void> addTime() async {
    final selected = await showTimePicker(context: context, initialTime: const TimeOfDay(hour: 19, minute: 0));
    if (!mounted || selected == null) return;
    final time = '${selected.hour.toString().padLeft(2, '0')}:${selected.minute.toString().padLeft(2, '0')}';
    setState(() {
      if (!times.contains(time)) times.add(time);
      times.sort();
      missingTime = false;
    });
  }

  TextFormField field(TextEditingController controller, String title, int max) =>
      TextFormField(
        controller: controller,
        maxLength: max,
        maxLines: max > 100 ? 3 : 1,
        textCapitalization: TextCapitalization.sentences,
        decoration: InputDecoration(labelText: title, alignLabelWithHint: true),
        validator: (value) => value!.trim().isEmpty ? 'Enter ${title.toLowerCase()}' : null,
      );

  @override
  Widget build(BuildContext context) {
    final reason = widget.routine['setup_question'] as String?;
    final tools = (widget.routine['tools'] as List?)?.whereType<String>() ?? const <String>[];
    return Scaffold(
      appBar: AppBar(title: const Text('Review routine')),
      body: SafeArea(child: Form(key: form, child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (widget.routine['state'] == 'draft' && tools.isNotEmpty) ...[
            Text('Raju’s suggestion', style: Theme.of(context).textTheme.titleMedium),
            Wrap(spacing: 8, children: [
              for (final tool in tools)
                Chip(label: Text(switch (tool) {
                  'check_in' => 'Confirm completion',
                  'follow_up' => 'Follow up once',
                  _ => 'Scheduled reminder',
                })),
            ]),
            const SizedBox(height: 8),
          ],
          if (reason != null && reason.isNotEmpty) ...[
            Text(reason),
            const SizedBox(height: 16),
          ],
          field(label, 'Routine name', 80),
          const SizedBox(height: 8),
          field(prompt, 'Reminder', 240),
          const SizedBox(height: 8),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Ask for confirmation'),
            subtitle: const Text('I’ll ask how it went.'),
            value: askConfirmation,
            onChanged: (value) => setState(() => askConfirmation = value),
          ),
          if (askConfirmation) field(question, 'Question to confirm', 240),
          const SizedBox(height: 12),
          Text('Daily times · IST', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            for (final time in times)
              InputChip(label: Text(time), onDeleted: () => setState(() => times.remove(time))),
            TextButton.icon(onPressed: times.length >= 3 ? null : addTime,
              icon: const Icon(Icons.add), label: const Text('Add time')),
          ]),
          if (missingTime)
            Text('Choose at least one time.', style: TextStyle(color: Theme.of(context).colorScheme.error)),
          if (askConfirmation) SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Follow up once'),
            subtitle: const Text('After no reply or a “not yet” reply'),
            value: followUpEnabled,
            onChanged: (value) => setState(() => followUpEnabled = value),
          ),
          if (askConfirmation && followUpEnabled) TextFormField(
            controller: followUp,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Wait time in minutes'),
            validator: (value) {
              final minutes = int.tryParse(value!.trim());
              return minutes == null || minutes < 5 || minutes > 120 ? 'Enter 5 to 120 minutes' : null;
            },
          ),
          if (askConfirmation) SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Ask to share check-in results'),
            subtitle: const Text('Each parent can choose what to share.'),
            value: sharing,
            onChanged: (value) => setState(() => sharing = value),
          ),
          FilledButton(
            onPressed: () {
              final valid = form.currentState!.validate();
              setState(() => missingTime = times.isEmpty);
              if (!valid || missingTime) return;
              Navigator.pop(context, {
                'label': label.text.trim(), 'prompt': prompt.text.trim(),
                'question': askConfirmation ? question.text.trim() : '', 'times': times,
                'follow_up_minutes': askConfirmation && followUpEnabled ? int.parse(followUp.text.trim()) : null,
                'share_summary': askConfirmation && sharing,
                if (widget.routine['revision'] != null) 'revision': widget.routine['revision'],
              });
            },
            child: const Text('Send for approval'),
          ),
        ],
      ))),
    );
  }
}

class ParentRoutines extends StatefulWidget {
  const ParentRoutines({super.key, required this.api, required this.hindi, required this.onNotifications});
  final Api api;
  final bool hindi;
  final Future<void> Function() onNotifications;

  @override
  State<ParentRoutines> createState() => _ParentRoutinesState();
}

class _ParentRoutinesState extends State<ParentRoutines> {
  List<Json>? routines;
  String? error;
  bool busy = false;

  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh() => run(load);
  Future<void> load() async {
    routines = ((await widget.api.call('/me/routines'))['routines'] as List).cast<Json>();
  }

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
    } catch (e) {
      error = errorText(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tr('Care routines', 'देखभाल की दिनचर्या'))),
    body: SafeArea(child: RefreshIndicator(
      onRefresh: refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(20),
        children: [
          if (busy) const LinearProgressIndicator(),
          if (error != null) ListTile(
            title: Text(error!),
            trailing: TextButton(onPressed: refresh, child: Text(tr('Reload', 'फिर देखें'))),
          ),
          if (routines?.isEmpty ?? false)
            RajuNote(tr('Your routines will show up here when they’re ready.',
              'आपकी दिनचर्या तैयार होने पर यहाँ दिखेगी।')),
          if (!demo && (routines?.any((routine) => routine['state'] == 'active') ?? false))
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: busy ? null : () => run(widget.onNotifications),
                icon: const Icon(Icons.notifications_outlined),
                label: Text(tr('Enable reminder notifications', 'रिमाइंडर सूचनाएँ चालू करें')),
              ),
            ),
          for (final routine in routines ?? const <Json>[])
            _ParentRoutineCard(
              key: ValueKey('${routine['id']}-${routine['revision']}-${routine['state']}-${routine['sharing']}'),
              routine: routine,
              hindi: widget.hindi,
              busy: busy,
              onDecision: (accept, sharing) => run(() async {
                await widget.api.call('/me/routines/${routine['id']}', method: 'PUT', data: {
                  'accept': accept, 'sharing': sharing,
                  if (routine['revision'] != null) 'revision': routine['revision'],
                });
                await load();
                if (accept && mounted) await widget.onNotifications();
              }),
            ),
        ],
      ),
    )),
  );
}

class _ParentRoutineCard extends StatefulWidget {
  const _ParentRoutineCard({super.key, required this.routine, required this.hindi,
    required this.busy, required this.onDecision});
  final Json routine;
  final bool hindi, busy;
  final void Function(bool, bool) onDecision;

  @override
  State<_ParentRoutineCard> createState() => _ParentRoutineCardState();
}

class _ParentRoutineCardState extends State<_ParentRoutineCard> {
  late bool share;

  @override
  void initState() {
    super.initState();
    share = widget.routine['sharing'] == true || widget.routine['sharing'] == 1;
  }

  String tr(String en, String hi) => widget.hindi ? hi : en;

  @override
  Widget build(BuildContext context) {
    final routine = widget.routine;
    final state = routine['state'];
    final followUp = routine['follow_up_minutes'];
    final question = routine['question'] as String;
    final canShare = routine['share_summary'] == true || routine['share_summary'] == 1;
    return Card(child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(routine['label'] as String, style: Theme.of(context).textTheme.titleLarge),
        Text([routineState(state, hindi: widget.hindi), routineTimes(routine)].where((s) => s.isNotEmpty).join(' · ')),
        const SizedBox(height: 10),
        Text(routine['prompt'] as String),
        if (question.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(question),
        ],
        if (followUp != null) ...[
          const SizedBox(height: 8),
          Text(tr('One follow-up after $followUp minutes.', '$followUp मिनट बाद एक बार फिर पूछा जाएगा।')),
        ],
        if (state == 'proposed' || state == 'active') ...[
          if (state == 'proposed' && question.isNotEmpty) Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Text(tr(
              'I may use Sarvam to understand your reply.',
              'मैं आपका जवाब समझने के लिए Sarvam का इस्तेमाल कर सकता हूँ।',
            )),
          ),
          if (canShare)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(tr('Share check-in results', 'जवाब का नतीजा साझा करें')),
              subtitle: Text(tr('Share how this check-in went. Manage chat access in Family sharing.',
                'इस रिमाइंडर का नतीजा साझा करें। चैट की अनुमति परिवार के साथ साझा करने की सेटिंग में बदलें।')),
              value: share,
              onChanged: widget.busy ? null : (value) => setState(() => share = value),
            ),
          Wrap(spacing: 12, children: [
            if (state == 'proposed' || canShare) FilledButton(
              onPressed: widget.busy ? null : () => widget.onDecision(true, canShare && share),
              child: Text(state == 'proposed' ? tr('Accept', 'मंज़ूर करें') : tr('Save sharing', 'सेव करें')),
            ),
            TextButton(
              onPressed: widget.busy ? null : () => widget.onDecision(false, false),
              child: Text(state == 'proposed' ? tr('Decline', 'अस्वीकार करें') : tr('Stop routine', 'दिनचर्या रोकें')),
            ),
          ]),
        ],
      ]),
    ));
  }
}
