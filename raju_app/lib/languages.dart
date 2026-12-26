import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

class ChatLanguage {
  const ChatLanguage(this.code, this.name, this.nativeName, this.bulbul);

  final String code, name, nativeName;
  final bool bulbul;

  static late final List<ChatLanguage> all;

  static Future<void> load() async {
    final rows = jsonDecode(await rootBundle.loadString('assets/languages.json')) as List;
    all = rows.map((row) => ChatLanguage(row['code'] as String, row['name'] as String,
      row['native'] as String, row['speech'] as bool)).toList(growable: false);
  }

  static ChatLanguage forCode(Object? code) => all.firstWhere((language) => language.code == code,
    orElse: () => all.firstWhere((language) => language.code == 'en'));

  String get label => nativeName == name ? name : '$name · $nativeName';
  String get androidLocale => '${code == 'od' ? 'or' : code}-IN';
}

Future<String?> showChatLanguages(BuildContext context, {String? selected}) =>
  showModalBottomSheet<String>(context: context, showDragHandle: true, isScrollControlled: true,
    useSafeArea: true, builder: (context) => FractionallySizedBox(heightFactor: .8,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 0, 16, 20), children: [
        Text('Chat languages', style: Theme.of(context).textTheme.headlineSmall),
        const Padding(padding: EdgeInsets.symmetric(vertical: 8), child: Text(
          'Type or speak in any of these languages with live Sarvam. For read-aloud, '
          'Raju uses Bulbul where available and can use a compatible Android voice.')),
        for (final language in ChatLanguage.all)
          ListTile(
            title: Text(language.label),
            subtitle: Text(language.bulbul ? 'Bulbul read-aloud' : 'Read-aloud with a compatible Android voice'),
            trailing: selected == language.code ? const Icon(Icons.check) : null,
            onTap: selected == null ? null : () => Navigator.pop(context, language.code),
          ),
      ]),
    ));

class LanguageOverview extends StatelessWidget {
  const LanguageOverview({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final voices = ChatLanguage.all.where((language) => language.bulbul).length;
    return Card(color: theme.colorScheme.secondaryContainer, child: ListTile(
      leading: const Icon(Icons.translate_outlined),
      title: Text('Care check-ins in ${ChatLanguage.all.length} languages'),
      subtitle: Text('Type or speak in your language with Sarvam. Bulbul reads messages aloud in $voices languages.'),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => showChatLanguages(context),
    ));
  }
}
