import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
// ignore: depend_on_referenced_packages
import 'package:image_picker_platform_interface/image_picker_platform_interface.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart';

/// Records the requests of a signed-in client and answers them with [answer].
class RecordingApi {
  RecordingApi(this.answer);

  final FutureOr<http.Response> Function(http.Request request) answer;
  final List<http.Request> requests = [];
  late final ApiClient client;

  List<http.Request> sent(String method) => [
    for (final request in requests)
      if (request.method == method) request,
  ];

  Map<String, dynamic> get lastBody =>
      jsonDecode(requests.last.body) as Map<String, dynamic>;

  /// Called inside the test, where its futures belong to the fake clock.
  static Future<RecordingApi> signIn(
    FutureOr<http.Response> Function(http.Request request) answer,
  ) async {
    AuthService.resetForTesting();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    final api = RecordingApi(answer);
    api.client = ApiClient(
      authService: auth,
      client: MockClient((request) async {
        api.requests.add(request);
        return api.answer(request);
      }),
    );
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: true,
    );
    return api;
  }
}

Future<void> showScreen(WidgetTester tester, Widget screen) async {
  tester.view
    ..physicalSize = const Size(900, 4000)
    ..devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: screen));
  await tester.pumpAndSettle();
}

final activeBranch = BranchRecord.fromJson(branchJson());

Map<String, dynamic> branchJson({String phone = '0590000001'}) => {
  'branch_id': 1,
  'branch_name': 'الخليل',
  'location': 'الشارع الرئيسي',
  'phone': phone,
  'email': null,
  'is_active': true,
  'created_at': '2026-12-01T00:00:00Z',
};

final documentBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGA'
  'WjR9awAAAABJRU5ErkJggg==',
);

/// Answers the camera and the gallery with the same small PNG.
class FakeImagePicker extends ImagePickerPlatform {
  FakeImagePicker._(this._path);

  final String _path;
  final List<ImageSource> sources = [];

  static FakeImagePicker install() {
    final directory = Directory.systemTemp.createTempSync('finex_document');
    final file = File('${directory.path}/document.png')
      ..writeAsBytesSync(documentBytes);
    addTearDown(() {
      try {
        directory.deleteSync(recursive: true);
      } on FileSystemException {
        // Windows may still hold the decoded preview open.
      }
    });
    return ImagePickerPlatform.instance = FakeImagePicker._(file.path);
  }

  @override
  Future<XFile?> getImageFromSource({
    required ImageSource source,
    ImagePickerOptions options = const ImagePickerOptions(),
  }) async {
    sources.add(source);
    return XFile.fromData(documentBytes, path: _path);
  }
}
