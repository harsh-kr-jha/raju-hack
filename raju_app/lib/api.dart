import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:firebase_auth/firebase_auth.dart';

const demo = bool.fromEnvironment('RAJU_DEMO');
const apiRoot = String.fromEnvironment('RAJU_API', defaultValue: 'http://10.0.2.2:8000');
const apkUrl = String.fromEnvironment('RAJU_APK_URL');

typedef Json = Map<String, dynamic>;

class Api {
  final _client = _newClient();
  String? demoPhone;

  bool get signedIn => demo ? demoPhone != null : FirebaseAuth.instance.currentUser != null;

  static HttpClient _newClient() => HttpClient()
    ..connectionTimeout = const Duration(seconds: 12)
    ..idleTimeout = const Duration(seconds: 3);

  Future<HttpClientRequest> _request(String path, String method, HttpClient client) async {
    final uri = Uri.parse('$apiRoot$path');
    if (!demo && uri.scheme != 'https') {
      throw Exception('Set RAJU_API to your HTTPS server.');
    }
    final token = demo ? demoPhone : await FirebaseAuth.instance.currentUser?.getIdToken();
    if (token == null) throw Exception('Sign in to continue.');
    final request = await client.openUrl(method, uri);
    request.headers.set(HttpHeaders.authorizationHeader, 'Bearer $token');
    return request;
  }

  Future<Json> call(String path, {String method = 'GET', Json? data}) async {
    try {
      return await _jsonRequest(path, method, data, _client);
    } on HttpException {
      if (method != 'GET') rethrow;
    } on SocketException {
      if (method != 'GET') rethrow;
    }
    // An idle socket can close just as a read starts. Retry on a fresh connection.
    final freshClient = _newClient();
    try {
      return await _jsonRequest(path, method, data, freshClient);
    } finally {
      freshClient.close(force: true);
    }
  }

  Future<Json> _jsonRequest(String path, String method, Json? data, HttpClient client) async {
    final request = await _request(path, method, client);
    if (data != null) {
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode(data));
    }
    final response = await request.close().timeout(const Duration(seconds: 25));
    final body = jsonDecode(await utf8.decoder.bind(response).join()) as Json;
    if (response.statusCode >= 400) {
      final detail = body['detail'];
      throw Exception(detail is String ? detail : 'Check your details and try again.');
    }
    return body;
  }

  Future<({Uint8List bytes, String mimeType})?> audio(Object messageId) async {
    final request = await _request('/chat/$messageId/audio', 'GET', _client);
    final response = await request.close().timeout(const Duration(seconds: 30));
    final mimeType = response.headers.contentType?.mimeType ?? '';
    if (response.statusCode != 200 || !mimeType.startsWith('audio/')) {
      await response.drain<void>().timeout(const Duration(seconds: 5));
      return null;
    }
    return (bytes: await _readBytes(response, 2000000), mimeType: mimeType);
  }

  Future<Uint8List> sharedAttachment(String path) async {
    final request = await _request(path, 'GET', _client);
    final response = await request.close().timeout(const Duration(seconds: 25));
    if (response.statusCode != 200) {
      await response.drain<void>().timeout(const Duration(seconds: 5));
      throw Exception('This attachment is unavailable.');
    }
    return _readBytes(response, 3000000);
  }

  Future<Uint8List> _readBytes(HttpClientResponse response, int maxBytes) async {
    final bytes = BytesBuilder(copy: false);
    await for (final chunk in response.timeout(const Duration(seconds: 10))) {
      bytes.add(chunk);
      if (bytes.length > maxBytes) throw Exception('This media file is too large.');
    }
    return bytes.takeBytes();
  }
}

String errorText(Object error) => error is FirebaseAuthException
    ? error.message ?? 'Sign-in failed. Try again.'
    : error.toString().replaceFirst('Exception: ', '');

String phoneNumber(String input) {
  final clean = input.replaceAll(RegExp(r'[ ()-]'), '');
  return clean.startsWith('+') ? clean : '+91$clean';
}
