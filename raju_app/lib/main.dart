import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/material.dart';

import 'api.dart';
import 'chat.dart';
import 'home.dart';
import 'languages.dart';
import 'theme.dart';
import 'welcome.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await ChatLanguage.load();
  String? setupProblem;
  if (!demo) {
    try {
      await Firebase.initializeApp();
    } catch (_) {
      setupProblem = 'Phone sign-in is unavailable. Install a Raju build configured for Firebase.';
    }
  }
  runApp(MaterialApp(
    title: 'Raju',
    theme: rajuTheme(),
    home: setupProblem == null ? const Raju() : Scaffold(
      appBar: AppBar(title: const Text('Raju')),
      body: Padding(padding: const EdgeInsets.all(24), child: Text(setupProblem)),
    ),
  ));
}

class Raju extends StatefulWidget {
  const Raju({super.key});
  @override
  State<Raju> createState() => _RajuState();
}

enum HomeEntry {
  buildHome('build_home', 'Build Home'),
  enterHome('enter_home', 'Enter into a Home');

  const HomeEntry(this.apiValue, this.title);
  final String apiValue, title;
}

class _RajuState extends State<Raju> {
  final api = Api();
  final phone = TextEditingController();
  final code = TextEditingController();
  Json? profile;
  HomeEntry? entry;
  String? verification, problem, registeredToken;
  int verificationAttempt = 0;
  bool busy = false;
  StreamSubscription<String>? tokenRefresh;

  @override
  void initState() {
    super.initState();
    if (api.signedIn) run(load);
  }

  @override
  void dispose() {
    tokenRefresh?.cancel();
    phone.dispose();
    code.dispose();
    super.dispose();
  }

  Future<void> run(Future<void> Function() action) async {
    if (!mounted || busy) return;
    setState(() { busy = true; problem = null; });
    try {
      await action();
    } catch (error) {
      if (mounted) setState(() => problem = errorText(error));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> load() async {
    final initialEntry = entry;
    var selected = initialEntry;
    if (selected == null) {
      final account = await api.call('/me');
      final ownsHome = account['home'] != null;
      final hasFamilyInvite = account['member'] != null;
      if (ownsHome == hasFamilyInvite) return;
      selected = ownsHome ? HomeEntry.buildHome : HomeEntry.enterHome;
    }
    var data = await api.call('/me?entry=${selected.apiValue}');
    if (data['entry'] == null && data['phone'] is String &&
        data.containsKey('home') && data.containsKey('member')) {
      // Older releases return the unfiltered /me response for either choice.
      final home = data['home'] as Json?;
      final member = data['member'] as Json?;
      data = {
        'phone': data['phone'],
        'entry': selected.apiValue,
        ...switch (selected) {
          HomeEntry.buildHome => {
            'home': home,
            'state': home == null ? 'create_home' : 'ready',
          },
          HomeEntry.enterHome => {
            'member': member,
            'state': switch (member) {
              null => 'waiting_for_invite',
              {'state': 'active', 'share_chat': Object()} => 'ready',
              _ => 'confirm_membership',
            },
          },
        },
      };
    }
    if (data['entry'] != selected.apiValue) {
      throw Exception('Home sign-in received an unexpected response. Try again.');
    }
    if (!mounted || entry != initialEntry) return;
    setState(() {
      profile = data;
      entry = selected;
    });
  }

  void selectEntry(HomeEntry selected) {
    setState(() {
      entry = selected;
      problem = null;
    });
    if (api.signedIn) run(load);
  }

  void showEntryChoices() {
    setState(() {
      verificationAttempt++;
      profile = null;
      entry = null;
      verification = null;
      problem = null;
      code.clear();
    });
  }

  Future<void> notifications() async {
    if (demo) return;
    final messaging = FirebaseMessaging.instance;
    final permission = await messaging.requestPermission();
    if (permission.authorizationStatus == AuthorizationStatus.denied) return;
    final token = await messaging.getToken();
    if (token != null) await register(token);
    tokenRefresh ??= messaging.onTokenRefresh.listen((value) async {
      try {
        await register(value);
      } catch (_) {
        // A refresh or a new sign-in can register the token again.
      }
    });
  }

  Future<void> register(String token) async {
    await api.call('/device', method: 'PUT', data: {'token': token});
    registeredToken = token;
  }

  Future<void> signOut() async {
    if (!demo) {
      await tokenRefresh?.cancel();
      tokenRefresh = null;
      try {
        final token = registeredToken ?? await FirebaseMessaging.instance.getToken();
        if (token != null) {
          await api.call('/device', method: 'DELETE', data: {'token': token});
        }
      } catch (_) {
        // Device registration can be unavailable while the API is offline.
      }
      try {
        await FirebaseMessaging.instance.deleteToken();
      } catch (_) {
        // Signing out still works when the messaging service is unavailable.
      }
      await FirebaseAuth.instance.signOut();
    }
    api.demoPhone = null;
    if (!mounted) return;
    showEntryChoices();
    setState(() {
      registeredToken = null;
      phone.clear();
    });
  }

  Future<void> requestCode() async {
    final number = phoneNumber(phone.text);
    if (!RegExp(r'^\+[1-9][0-9]{7,14}$').hasMatch(number)) {
      throw Exception('Enter your mobile number with its country code.');
    }
    if (demo) {
      api.demoPhone = number;
      try {
        await load();
      } catch (_) {
        api.demoPhone = null;
        rethrow;
      }
      return;
    }
    final attempt = ++verificationAttempt;
    bool current() => mounted && verificationAttempt == attempt;
    await FirebaseAuth.instance.verifyPhoneNumber(
      phoneNumber: number,
      verificationCompleted: (credential) async {
        if (!current() || api.signedIn) return;
        try {
          await FirebaseAuth.instance.signInWithCredential(credential);
          if (current()) await load();
        } catch (error) {
          if (current()) setState(() => problem = errorText(error));
        }
      },
      verificationFailed: (error) {
        if (current()) setState(() => problem = errorText(error));
      },
      codeSent: (id, _) {
        if (current() && !api.signedIn) setState(() => verification = id);
      },
      codeAutoRetrievalTimeout: (id) {
        if (current() && !api.signedIn) setState(() => verification ??= id);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final selected = entry;
    final state = profile?['state'];
    final member = profile?['member'] as Json?;
    if (selected == HomeEntry.buildHome && (state == 'create_home' || state == 'ready')) {
      return CareHome(api: api, onSignOut: signOut, onNotifications: notifications);
    }
    if (selected == HomeEntry.enterHome && state == 'ready' && member != null) {
      return Chat(api: api, member: member, onSignOut: signOut, onChanged: load,
        onNotifications: notifications);
    }
    if (selected == null) {
      return WelcomePage(
        busy: busy,
        problem: problem,
        onBuildHome: () => selectEntry(HomeEntry.buildHome),
        onEnterHome: () => selectEntry(HomeEntry.enterHome),
        onRetry: api.signedIn && problem != null ? () => run(load) : null,
        onSignOut: api.signedIn ? () => run(signOut) : null,
      );
    }
    final isParent = selected == HomeEntry.enterHome;
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
          icon: const BackButtonIcon(),
          tooltip: MaterialLocalizations.of(context).backButtonTooltip,
          onPressed: busy ? null : showEntryChoices,
        ),
        title: Text(selected.title),
      ),
      body: RajuBackdrop(child: SafeArea(child: ListView(padding: const EdgeInsets.all(24), children: [
        if (isParent && profile != null)
          if (state == 'confirm_membership' && member != null)
            JoinHome(key: ValueKey(member['owner']), member: member, busy: busy,
              onJoin: (accept, reminders, sharing) => run(() async {
              await api.call('/membership', method: 'PUT',
                data: {'accept': accept, 'reminders': reminders, 'owner': member['owner'],
                  'sharing': sharing || member['sharing'] == 1,
                  if (accept) 'share_chat': sharing});
              await load();
              if (accept && reminders) await notifications();
            }), onSignOut: () => run(signOut))
          else ...[
            Text('Waiting for your invitation', style: theme.textTheme.headlineSmall),
            const SizedBox(height: 12),
            Text("Ask your family to invite ${profile!['phone']} to their Raju home."),
            const SizedBox(height: 20),
            FilledButton(onPressed: busy ? null : () => run(load),
              child: const Text('Check for invitation')),
            TextButton(onPressed: busy ? null : () => run(signOut),
              child: const Text('Use a different mobile number')),
          ]
        else ...[
          Text(isParent ? 'Sign in to talk to Raju' : 'Set up a home for your parents',
            style: theme.textTheme.headlineSmall),
          const SizedBox(height: 12),
          if (!api.signedIn) ...[
            Text(isParent
              ? 'Use the mobile number your family invited.'
              : 'Use your own mobile number. You’ll add your parents’ numbers after signing in.'),
            const SizedBox(height: 16),
            TextField(controller: phone, keyboardType: TextInputType.phone,
              autofillHints: const [AutofillHints.telephoneNumber],
              enabled: !busy && verification == null, decoration: InputDecoration(
                labelText: isParent ? 'Mobile number · मोबाइल नंबर' : 'Your mobile number',
                hintText: demo ? (isParent ? '+15550100102' : '+15550100101') : '+91')),
            const SizedBox(height: 12),
            if (!demo)
              const Text('Google uses your number to send a sign-in code and prevent abuse.'),
            if (verification != null) ...[
              const SizedBox(height: 12),
              TextField(controller: code, keyboardType: TextInputType.number,
                enabled: !busy, autofillHints: const [AutofillHints.oneTimeCode],
                decoration: const InputDecoration(labelText: 'SMS code · एसएमएस कोड')),
            ],
            const SizedBox(height: 12),
          ],
          FilledButton(onPressed: busy ? null : () => run(() async {
            if (api.signedIn) {
              await load();
            } else if (verification == null) {
              await requestCode();
            } else {
              await FirebaseAuth.instance.signInWithCredential(PhoneAuthProvider.credential(
                verificationId: verification!, smsCode: code.text.trim()));
              await load();
            }
          }), child: Text(api.signedIn ? 'Retry connection'
            : demo ? 'Continue' : verification == null ? 'Send SMS code' : 'Verify code')),
          if (verification != null && !api.signedIn)
            TextButton(onPressed: busy ? null : () => run(requestCode), child: const Text('Resend code')),
          if (api.signedIn)
            TextButton(onPressed: busy ? null : () => run(signOut),
              child: const Text('Use a different mobile number')),
        ],
        if (busy) const LinearProgressIndicator(),
        if (problem != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(problem!)),
      ]))),
    );
  }
}

class JoinHome extends StatefulWidget {
  const JoinHome({super.key, required this.member, required this.busy,
    required this.onJoin, required this.onSignOut});
  final Json member;
  final bool busy;
  final void Function(bool accept, bool reminders, bool sharing) onJoin;
  final VoidCallback onSignOut;

  @override
  State<JoinHome> createState() => _JoinHomeState();
}

class _JoinHomeState extends State<JoinHome> {
  late bool reminders = widget.member['state'] == 'invited' || widget.member['reminders'] == 1;

  @override
  Widget build(BuildContext context) {
    final hindi = widget.member['language'] == 'hi';
    final invited = widget.member['state'] == 'invited';
    final homeName = widget.member['home_name'];
    final recipient = '$homeName (${widget.member['owner']})';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(invited
        ? (hindi ? '$homeName में जुड़ें' : 'Join $homeName')
        : (hindi ? '$recipient के साथ क्या साझा करें?' : 'What would you like to share with $recipient?'),
        style: Theme.of(context).textTheme.headlineSmall),
      const SizedBox(height: 12),
      if (invited) ...[
        Text(hindi ? '${widget.member['owner']} ने आपको बुलाया है।'
          : 'You were invited by ${widget.member['owner']}.'),
        const SizedBox(height: 12),
      ],
      Text(hindi
        ? 'अगर आप अनुमति दें, तो वे आपकी चैट, खाने और बातचीत के सारांश, और अब से भेजी गई फ़ोटो और आवाज़ के संदेश देख सकेंगे। आप बाद में सेटिंग्स में इसे बदल सकते हैं।'
        : 'If you agree, they can read our chats and summaries, and open photos or voice notes you send from now on. You can change this in Settings.'),
      const SizedBox(height: 12),
      Text(hindi
        ? 'राजू आपके जवाब दर्ज करता है। जवाब समझने और साझा सारांश बनाने के लिए राजू Sarvam का इस्तेमाल कर सकता है।'
        : 'I keep our messages and may use Sarvam to understand them and write shared summaries.'),
      if (invited)
        SwitchListTile(title: Text(hindi ? 'दोपहर का रिमाइंडर' : 'Lunch reminders'),
          subtitle: Text('${widget.member['lunch']} IST'), value: reminders,
          onChanged: widget.busy ? null : (value) => setState(() => reminders = value)),
      FilledButton(onPressed: widget.busy ? null : () => widget.onJoin(true, reminders, true),
        child: Text(hindi ? 'चैट और सारांश साझा करें' : invited ? 'Join and share' : 'Share chat and summaries')),
      OutlinedButton(onPressed: widget.busy ? null : () => widget.onJoin(true, reminders, false),
        child: Text(hindi ? 'चैट निजी रखें' : invited ? 'Join with chat private' : 'Keep chat private')),
      if (invited)
        TextButton(onPressed: widget.busy ? null : () => widget.onJoin(false, false, false),
          child: Text(hindi ? 'निमंत्रण अस्वीकार करें' : 'Decline invitation')),
      TextButton(onPressed: widget.busy ? null : widget.onSignOut,
        child: Text(hindi ? 'साइन आउट' : 'Sign out')),
    ]);
  }
}
