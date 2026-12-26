import 'package:flutter/material.dart';
import 'api.dart';

const wellbeingPaper = Color(0xFFFFF8EE);
const _ink = Color(0xFF2F332A);
const _muted = Color(0xFF656455);
const _line = Color(0xFFECE0D2);
const _cream = Color(0xFFFFFCF6);
const _forest = Color(0xFF293D32);

const _styles = <String, (IconData, Color, Color)>{
  'physical': (Icons.favorite_border_rounded, Color(0xFF9A4C38), Color(0xFFF8E3D7)),
  'mood': (Icons.wb_sunny_outlined, Color(0xFF8C5B17), Color(0xFFF9E9C9)),
  'sleep': (Icons.nights_stay_outlined, Color(0xFF6F537B), Color(0xFFEEE4F1)),
  'meals': (Icons.restaurant_rounded, Color(0xFF89613F), Color(0xFFF3E7D6)),
  'activity': (Icons.directions_walk_rounded, Color(0xFF436B51), Color(0xFFE3EBDD)),
};

String _date(String date) {
  final parsed = DateTime.tryParse(date);
  if (parsed == null) return date;
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${parsed.day} ${months[parsed.month - 1]}';
}

String _sleep(int minutes) =>
    '${minutes ~/ 60}h${minutes % 60 == 0 ? '' : ' ${minutes % 60}m'}';

BoxDecoration _panel({Color color = _cream, Color border = _line}) =>
    BoxDecoration(color: color, borderRadius: BorderRadius.circular(21), border: Border.all(color: border));

class WellbeingSections extends StatelessWidget {
  const WellbeingSections({super.key, required this.stats, required this.goals});
  final Json stats;
  final List<dynamic> goals;

  @override
  Widget build(BuildContext context) {
    final metrics = (stats['cards'] as List? ?? []).cast<Json>();
    final days = (stats['plot_days'] as List? ?? []).cast<String>();
    final alerts = (stats['attention'] as List? ?? []).cast<Json>();
    final notable = stats['notable'] as Json?;
    final urgent = stats['open_incidents'] as int? ?? 0;
    final starter = stats['starter'] as String?;
    final compare = stats['comparison_available'] == true;
    final activity = metrics.where((card) => card['key'] == 'activity').firstOrNull;

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _Overview(metrics: metrics, stats: stats),
      if (urgent > 0 || alerts.isNotEmpty || notable != null) ...[
        const _SectionTitle('Worth a check-in'),
        if (urgent > 0)
          _Notice(icon: Icons.notifications_active_outlined,
            title: urgent == 1 ? 'Help request open' : '$urgent help requests open',
            detail: 'Open Home to call or acknowledge.'),
        for (final alert in alerts)
          _Notice(icon: Icons.repeat_rounded, title: '${alert['label']} · ${alert['days']} days',
            detail: alert['detail'] as String),
        if (notable != null)
          _Notice(icon: Icons.chat_bubble_outline_rounded, title: 'Recent change · ${_date(notable['at'] as String)}',
            detail: notable['detail'] as String),
      ],
      const _SectionTitle('Wellbeing trends', sub: 'From shared conversations'),
      LayoutBuilder(builder: (context, box) {
        final width = (box.maxWidth - 12) / 2;
        return Wrap(spacing: 12, runSpacing: 12, children: [
          for (final metric in metrics)
            if (metric['key'] != 'activity')
              SizedBox(width: box.maxWidth < 300 ? box.maxWidth : width,
                child: _MetricCard(metric: metric, compare: compare)),
        ]);
      }),
      if (activity != null) ...[
        const SizedBox(height: 12),
        _ActivityCard(metric: activity, dates: days, compare: compare),
      ],
      if (goals.isNotEmpty) ...[
        const _SectionTitle('Shared goals', sub: 'Last 7 complete days compared with the previous 7'),
        Container(decoration: _panel(), padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Column(children: [
            for (var i = 0; i < goals.length; i++) ...[
              if (i != 0) const Divider(height: 1, color: _line),
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(goals[i]['label'] as String, style: const TextStyle(color: _ink, fontWeight: FontWeight.w700)),
                subtitle: Text('${goals[i]['status']} · ${goals[i]['reported_days'][0]} reported days'
                  ' vs ${goals[i]['reported_days'][1]}', style: const TextStyle(color: _muted)),
                trailing: const Icon(Icons.flag_outlined, color: _muted),
              ),
            ],
          ]),
        ),
      ],
      if (starter != null) ...[
        const SizedBox(height: 20),
        Container(decoration: _panel(color: const Color(0xFFF4E8D6)), padding: const EdgeInsets.all(17),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Row(children: [
              Icon(Icons.chat_bubble_outline_rounded, color: Color(0xFF87523A), size: 18),
              SizedBox(width: 8),
              Text('ON YOUR NEXT CALL', style: TextStyle(color: Color(0xFF87523A),
                fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 1.5)),
            ]),
            const SizedBox(height: 8),
            Text(starter, style: const TextStyle(color: _ink, fontSize: 19, height: 1.25, fontWeight: FontWeight.w600)),
          ]),
        ),
      ],
    ]);
  }
}

class _SectionTitle extends StatelessWidget {
  const _SectionTitle(this.title, {this.sub});
  final String title;
  final String? sub;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 21, bottom: 10),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: const TextStyle(color: _ink, fontWeight: FontWeight.w800, fontSize: 21, letterSpacing: -.5)),
      if (sub != null) Text(sub!, style: const TextStyle(color: _muted, fontSize: 12)),
    ]),
  );
}

class _Overview extends StatelessWidget {
  const _Overview({required this.metrics, required this.stats});
  final List<Json> metrics;
  final Json stats;

  @override
  Widget build(BuildContext context) {
    final covered = metrics.where((metric) => (metric['reported_days'] as int? ?? 0) > 0).length;
    final reportDays = stats['coverage_days'] as int? ?? 0;
    final periodDays = stats['period_days'] as int? ?? 1;
    return Container(
      padding: const EdgeInsets.fromLTRB(19, 18, 16, 16),
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(23), gradient: const LinearGradient(
        begin: Alignment.topLeft, end: Alignment.bottomRight,
        colors: [_forest, Color(0xFF435841)],
      )),
      child: Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${_date(stats['start'] as String)} – ${_date(stats['end'] as String)}',
            style: const TextStyle(color: Color(0xFFE4DDC5), fontSize: 12, fontWeight: FontWeight.w600)),
          const SizedBox(height: 6),
          Text(covered == 0 ? 'No reports yet' : '$reportDays of $periodDays days',
            style: const TextStyle(color: Color(0xFFFFF7E8), fontSize: 27, fontWeight: FontWeight.w700,
              letterSpacing: -.9, height: 1.1)),
          const SizedBox(height: 6),
          Text(covered == 0 ? 'Shared updates appear here' : 'With shared wellbeing reports',
            style: const TextStyle(color: Color(0xFFE9E3D1), fontSize: 12)),
        ])),
        Tooltip(message: 'Areas with reports', child: Wrap(spacing: 4, runSpacing: 4, children: [
          for (final metric in metrics)
            Container(width: 9, height: 32, decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(9),
              color: (metric['reported_days'] as int? ?? 0) > 0
                ? _styles[metric['key']]!.$3 : const Color(0xFF657664),
            )),
        ])),
      ]),
    );
  }
}

class _Notice extends StatelessWidget {
  const _Notice({required this.icon, required this.title, required this.detail});
  final IconData icon;
  final String title, detail;

  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 7),
    padding: const EdgeInsets.all(12),
    decoration: _panel(color: const Color(0xFFFFECDD), border: const Color(0xFFF0D8C6)),
    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Icon(icon, color: const Color(0xFF9A4C38), size: 19),
      const SizedBox(width: 10),
      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(title, style: const TextStyle(color: _ink, fontWeight: FontWeight.w800, fontSize: 13)),
        const SizedBox(height: 2),
        Text(detail, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: _muted, fontSize: 12)),
      ])),
    ]),
  );
}

class _MetricCard extends StatelessWidget {
  const _MetricCard({required this.metric, required this.compare});
  final Json metric;
  final bool compare;

  @override
  Widget build(BuildContext context) {
    final key = metric['key'] as String;
    final (icon, accent, tint) = _styles[key]!;
    final value = metric['value'] as int?;
    final prior = metric['previous'] as int?;
    final count = metric['measured_days'] as int;
    final points = (metric['points'] as List).cast<int?>();
    final sleep = key == 'sleep';
    return Container(
      padding: const EdgeInsets.all(13),
      decoration: _panel(),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Container(padding: const EdgeInsets.all(6), decoration: BoxDecoration(color: tint, borderRadius: BorderRadius.circular(9)),
            child: Icon(icon, color: accent, size: 16)),
          const SizedBox(width: 6),
          Expanded(child: Text(key == 'physical' ? 'Physical' : metric['label'] as String,
            semanticsLabel: metric['label'] as String,
            style: const TextStyle(color: _ink, fontSize: 13, fontWeight: FontWeight.w800))),
        ]),
        const SizedBox(height: 9),
        Text(value == null ? '—' : sleep ? _sleep(value) : '$value', style: TextStyle(
          color: accent, fontSize: 27, fontWeight: FontWeight.w800, height: 1, letterSpacing: -.7)),
        const SizedBox(height: 5),
        Text(value == null
          ? (sleep && (metric['reported_days'] as int) > 0 ? 'No duration shared' : 'No reports')
          : sleep ? 'Avg · $count nights shared' : metric['unit'] as String,
          style: const TextStyle(color: _muted, fontSize: 11)),
        const SizedBox(height: 7),
        SizedBox(height: 26, width: double.infinity,
          child: CustomPaint(painter: _Sparkline(points, accent, magnify: sleep))),
        const SizedBox(height: 6),
        Text(!compare ? 'All shared history'
          : prior == null ? 'No prior reports'
          : sleep ? '${_sleep(prior)} avg prior period'
          : '$prior ${prior == 1 ? 'day' : 'days'} prior period',
          style: const TextStyle(color: _muted, fontSize: 10)),
      ]),
    );
  }
}

class _Sparkline extends CustomPainter {
  const _Sparkline(this.points, this.color, {required this.magnify});
  final List<int?> points;
  final Color color;
  final bool magnify;

  @override
  void paint(Canvas canvas, Size size) {
    if (points.isEmpty) return;
    final maximum = points.fold(1, (int top, next) => next != null && next > top ? next : top);
    final lowest = points.fold(maximum, (int low, next) => next != null && next < low ? next : low);
    final baseline = magnify ? (lowest - 15).clamp(0, maximum - 1) : 0;
    final step = (size.width - 6) / (points.length > 1 ? points.length - 1 : 1);
    final guide = Paint()..color = _line..strokeWidth = 1;
    final ink = Paint()..color = color..strokeWidth = 1.7..strokeCap = StrokeCap.round;
    Offset? last;
    for (var i = 0; i < points.length; i++) {
      final x = points.length == 1 ? size.width / 2 : 3 + step * i;
      final number = points[i];
      if (number == null) {
        canvas.drawCircle(Offset(x, size.height - 2), 1.1, guide);
        last = null;
        continue;
      }
      final point = Offset(x, size.height - 4 - (size.height - 8) * (number - baseline) / (maximum - baseline));
      if (last != null) canvas.drawLine(last, point, ink);
      canvas.drawCircle(point, points.length > 14 ? 1.4 : 2.1, ink);
      last = point;
    }
  }

  @override
  bool shouldRepaint(_Sparkline oldDelegate) =>
      oldDelegate.points != points || oldDelegate.color != color || oldDelegate.magnify != magnify;
}

class _ActivityCard extends StatelessWidget {
  const _ActivityCard({required this.metric, required this.dates, required this.compare});
  final Json metric;
  final List<String> dates;
  final bool compare;
  static const active = Color(0xFF527957);
  static const rest = Color(0xFFDEC4A5);
  static const unknown = Color(0xFFF0E9DE);
  String status(int? value) => value == 1 ? 'Activity reported' : value == 0 ? 'Rest or skipped' : 'No report';

  @override
  Widget build(BuildContext context) {
    final points = (metric['points'] as List).cast<int?>();
    final value = metric['value'] as int?;
    final prior = metric['previous'] as int?;
    return Container(decoration: _panel(), padding: const EdgeInsets.all(15),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.directions_walk_rounded, color: active, size: 22),
          const SizedBox(width: 6),
          const Expanded(child: Text('Activity', style: TextStyle(color: _ink, fontSize: 15, fontWeight: FontWeight.w800))),
          Text(!compare ? 'All shared history' : prior == null ? 'No prior reports'
            : '$prior active ${prior == 1 ? 'day' : 'days'} prior period',
            style: const TextStyle(color: _muted, fontSize: 10)),
        ]),
        const SizedBox(height: 6),
        Text(value == null ? 'No activity reports' : '$value reported active ${value == 1 ? 'day' : 'days'}',
          style: const TextStyle(color: _ink, fontSize: 20, fontWeight: FontWeight.w700, letterSpacing: -.3)),
        const SizedBox(height: 12),
        LayoutBuilder(builder: (context, box) {
          final cols = points.length > 14 ? 10 : points.length > 7 ? 7 : points.length.clamp(1, 7);
          final width = (box.maxWidth - 4 * (cols - 1)) / cols;
          return Wrap(spacing: 4, runSpacing: 4, children: [
            for (var i = 0; i < points.length; i++)
              Tooltip(message: '${_date(dates[i])} · ${status(points[i])}', child: Container(
                width: width - .1, height: 23,
                decoration: BoxDecoration(color: points[i] == 1 ? active : points[i] == 0 ? rest : unknown,
                  borderRadius: BorderRadius.circular(5)),
                alignment: Alignment.center,
                child: Text(DateTime.parse(dates[i]).day.toString(), style: TextStyle(
                  fontSize: 9, color: points[i] == 1 ? Colors.white : _muted, fontWeight: FontWeight.w700)),
              )),
          ]);
        }),
        const SizedBox(height: 9),
        const Wrap(spacing: 12, runSpacing: 4, children: [
          _Key(active, 'Active'), _Key(rest, 'Rest / skipped'), _Key(unknown, 'No report'),
        ]),
        if (dates.length >= 30) const Padding(padding: EdgeInsets.only(top: 5),
          child: Text('Calendar shows the latest 30 days', style: TextStyle(color: _muted, fontSize: 10))),
      ]),
    );
  }
}

class _Key extends StatelessWidget {
  const _Key(this.color, this.label);
  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
    Container(width: 8, height: 8, decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(2))),
    const SizedBox(width: 4),
    Text(label, style: const TextStyle(color: _muted, fontSize: 10)),
  ]);
}
