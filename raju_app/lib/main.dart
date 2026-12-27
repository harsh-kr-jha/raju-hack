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

class _RajuState extends State<Raju> {
  final api = Api();
  final phone = TextEditingController();
  final code = TextEditingController();
  Json? profile;
  String? role, verification, problem, registeredToken;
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
    final data = await api.call('/me');
    if (!mounted) return;
    setState(() {
      profile = data;
      role = data['member'] != null && (role != 'taker' || data['home'] == null)
          ? 'receiver'
          : data['home'] != null && role != 'receiver' ? 'taker' : role;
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
    setState(() {
      profile = null;
      role = null;
      verification = null;
      registeredToken = null;
      phone.clear();
      code.clear();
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
    await FirebaseAuth.instance.verifyPhoneNumber(
      phoneNumber: number,
      verificationCompleted: (credential) async {
        if (!mounted) return;
        try {
          await FirebaseAuth.instance.signInWithCredential(credential);
          await load();
        } catch (error) {
          if (mounted) setState(() => problem = errorText(error));
        }
      },
      verificationFailed: (error) {
        if (mounted) setState(() => problem = errorText(error));
      },
      codeSent: (id, _) {
        if (mounted) setState(() => verification = id);
      },
      codeAutoRetrievalTimeout: (id) {
        if (mounted && profile == null) setState(() => verification ??= id);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final member = profile?['member'] as Json?;
    if (profile != null && role == 'taker') {
      return CareHome(api: api, onSignOut: signOut, onNotifications: notifications);
    }
    if (profile != null && role == 'receiver' && member?['state'] == 'active' &&
        member?['share_chat'] != null) {
      return Chat(api: api, member: member!, onSignOut: signOut, onChanged: load,
        onNotifications: notifications);
    }
    return Scaffold(
      appBar: AppBar(title: const Text('Raju')),
      body: SafeArea(child: ListView(padding: const EdgeInsets.all(24), children: [
        if (profile != null && role == 'receiver')
          if (member != null)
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
            const Text('Ask your family to check the number they added.'),
            FilledButton(onPressed: busy ? null : () => run(load), child: const Text('Check again')),
            TextButton(onPressed: () => run(signOut), child: const Text('Sign out')),
          ]
        else if (role == null) ...[
          const Align(alignment: Alignment.centerLeft, child: RajuMark(size: 56)),
          const SizedBox(height: 16),
          Text('How will you use Raju?', style: Theme.of(context).textTheme.headlineMedium),
          const SizedBox(height: 16),
          const LanguageOverview(),
          Card(child: ListTile(
            leading: const Icon(Icons.family_restroom_outlined),
            title: const Text('Care Taker'),
            subtitle: const Text('Set up reminders for someone you care for'),
            trailing: const Icon(Icons.chevron_right),
            onTap: busy ? null : () => setState(() => role = 'taker'),
          )),
          Card(child: ListTile(
            leading: const Icon(Icons.chat_bubble_outline),
            title: const Text('Care Receiver'),
            subtitle: const Text('Get reminders and reply to Raju'),
            trailing: const Icon(Icons.chevron_right),
            onTap: busy ? null : () => setState(() => role = 'receiver'),
          )),
          const SizedBox(height: 12),
          TextButton(onPressed: () => setState(() => role = 'receiver'), child: const Text('मुझे रिमाइंडर चाहिए')),
          if (api.signedIn && profile == null)
            TextButton(onPressed: () => run(load), child: const Text('Retry connection')),
        ] else ...[
          Text(role == 'receiver' ? 'Your mobile number · मोबाइल नंबर' : 'Your mobile number'),
          const SizedBox(height: 12),
          TextField(controller: phone, keyboardType: TextInputType.phone,
            enabled: verification == null, decoration: InputDecoration(hintText: demo ? '+15550100102' : '+91')),
          const SizedBox(height: 12),
          if (!demo)
            const Text('Use your phone number to sign up or sign in. Raju sends it to Google for SMS verification and abuse prevention.'),
          if (verification != null)
            TextField(controller: code, keyboardType: TextInputType.number,
              autofillHints: const [AutofillHints.oneTimeCode],
              decoration: const InputDecoration(labelText: 'SMS code · एसएमएस कोड')),
          const SizedBox(height: 12),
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
          if (verification != null)
            TextButton(onPressed: busy ? null : () => run(requestCode), child: const Text('Resend code')),
          TextButton(onPressed: busy ? null : () => setState(() {
            role = null; verification = null; problem = null;
          }), child: const Text('Back')),
        ],
        if (busy) const LinearProgressIndicator(),
        if (problem != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(problem!)),
      ])),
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
    final recipient = '${widget.member['home_name']} (${widget.member['owner']})';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(hindi ? '$recipient के साथ क्या साझा करें?' : 'What would you like to share with $recipient?',
        style: Theme.of(context).textTheme.headlineSmall),
      const SizedBox(height: 12),
      Text(hindi
        ? 'अगर आप अनुमति दें, तो वे आपकी चैट, खाने और बातचीत के सारांश, और अब से भेजी गई फ़ोटो और आवाज़ के संदेश देख सकेंगे। आप बाद में सेटिंग्स में इसे बदल सकते हैं।'
        : 'If you choose to share, they can read your chat and meal and conversation summaries, and see photos and listen to voice notes you send from now on. You can change sharing in Settings.'),
      const SizedBox(height: 12),
      Text(hindi
        ? 'राजू आपके जवाब दर्ज करता है। जवाब समझने और साझा सारांश बनाने के लिए राजू Sarvam का इस्तेमाल कर सकता है।'
        : 'Raju stores your replies and may use Sarvam to understand them and generate shared summaries.'),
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
