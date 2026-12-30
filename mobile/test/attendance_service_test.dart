import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/session_context.dart';

import 'attendance_test_support.dart';
import 'form_test_support.dart';
import 'transfer_test_support.dart';

Matcher fails(AttendanceErrorKind kind, [String? message]) => throwsA(
  isA<AttendanceException>()
      .having((e) => e.kind, 'kind', kind)
      .having((e) => e.message, 'message', message ?? isNotEmpty)
      .having((e) => '$e', 'Arabic text', matches(RegExp('[\u0600-\u06FF]'))),
);

void main() {
  tearDown(FinExSession.clear);

  test('the server decides that a scan is in, then out', () async {
    final backend = await FakeAttendanceBackend.signIn();

    final first = AttendanceScanRequest(qrPayload);
    final checkIn = await backend.service.scan(first);
    final checkOut = await backend.service.scan(
      AttendanceScanRequest(qrPayload),
    );

    expect(checkIn.eventType, AttendanceEventType.checkIn);
    expect(checkIn.occurredAt, DateTime.parse('2026-12-17T09:00:00Z'));
    expect(checkIn.replayed, isFalse);
    expect(checkIn.attendance.status, AttendanceSessionStatus.open);
    expect(checkOut.eventType, AttendanceEventType.checkOut);
    expect(checkOut.attendance.status, AttendanceSessionStatus.closed);
    expect(checkOut.attendance.actualHours, '8.00');
    expect(backend.api.requests.first.url.path, '/api/attendance/scan');
    // Exactly the fields the server accepts, and a new id for a new scan.
    expect(backend.scans.first, {
      'qr_payload': qrPayload,
      'client_request_id': first.clientRequestId,
    });
    expect(
      first.clientRequestId,
      matches(RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab]')),
    );
    expect(backend.scans[1]['client_request_id'], isNot(first.clientRequestId));
  });

  for (final (name, failure) in <(String, Object)>[
    ('a timeout', TimeoutException('slow')),
    ('a lost connection', http.ClientException('lost')),
    ('a server error', http.Response('Internal Server Error', 500)),
    ('an unreadable answer', http.Response('<html>', 200)),
  ]) {
    test('after $name the same scan is sent again', () async {
      final backend = await FakeAttendanceBackend.signIn();
      backend.failures.add(failure);

      final result = await backend.service.scan(
        AttendanceScanRequest(qrPayload),
      );

      expect(result.eventType, AttendanceEventType.checkIn);
      expect(result.replayed, failure is! http.Response);
      expect(backend.scans, hasLength(2));
      expect(backend.scans[1], backend.scans[0]);
      expect(backend.recorded, hasLength(1));
    });
  }

  test('without any answer the scan stays unconfirmed and repeatable', () async {
    final backend = await FakeAttendanceBackend.signIn();
    backend.failures.addAll([TimeoutException('1'), TimeoutException('2')]);
    final scan = AttendanceScanRequest(qrPayload);

    await expectLater(
      backend.service.scan(scan),
      fails(AttendanceErrorKind.unconfirmed),
    );
    final result = await backend.service.scan(scan);

    expect(result.replayed, isTrue);
    expect(result.eventType, AttendanceEventType.checkIn);
    expect({for (final s in backend.scans) s['client_request_id']}, {
      scan.clientRequestId,
    });
    expect(backend.recorded, hasLength(1));
  });

  for (final (status, kind) in [
    (403, AttendanceErrorKind.forbidden),
    (404, AttendanceErrorKind.notFound),
    (409, AttendanceErrorKind.conflict),
    (422, AttendanceErrorKind.invalid),
  ]) {
    test('a $status is final and explained in Arabic', () async {
      final backend = await FakeAttendanceBackend.signIn();
      backend.failures.add(
        jsonReply({'detail': status == 422 ? [] : 'رسالة الخادم'}, status),
      );

      await expectLater(
        backend.service.scan(AttendanceScanRequest(qrPayload)),
        fails(kind, status == 409 ? 'رسالة الخادم' : null),
      );
      expect(backend.scans, hasLength(1));
      expect(backend.recorded, isEmpty);
    });
  }

  test('an expired session is reported once and not as a lost scan', () async {
    final backend = await FakeAttendanceBackend.signIn();
    backend.failures.add(jsonReply({'detail': 'expired'}, 401));

    await http.runWithClient(
      () => expectLater(
        backend.service.scan(AttendanceScanRequest(qrPayload)),
        fails(AttendanceErrorKind.session),
      ),
      () => MockClient((_) async => jsonReply({'detail': 'expired'}, 401)),
    );
    expect(backend.scans, hasLength(1));
  });

  test('a renewed session repeats the same scan', () async {
    final backend = await FakeAttendanceBackend.signIn();
    backend.failures.add(jsonReply({'detail': 'expired'}, 401));

    await http.runWithClient(
      () => backend.service.scan(AttendanceScanRequest(qrPayload)),
      () => MockClient(
        (_) async => jsonReply({'access_token': 'a2', 'refresh_token': 'r2'}),
      ),
    );
    expect(backend.scans, hasLength(2));
    expect(backend.scans[1], backend.scans[0]);
  });

  test('the status holds the open session and the review notice', () async {
    final backend = await FakeAttendanceBackend.signIn(
      open: true,
      underReview: true,
    );
    final status = await backend.service.getStatus();
    expect(status.openSession!.id, 12);
    expect(status.hasSessionUnderReview, isTrue);

    backend
      ..open = false
      ..underReview = false;
    final none = await backend.service.getStatus();
    expect(none.openSession, isNull);
    expect(none.hasSessionUnderReview, isFalse);
  });

  test('own attendance keeps the status of each session', () async {
    final backend = await FakeAttendanceBackend.signIn();
    backend.history = [
      sessionJson(id: 3),
      sessionJson(id: 2, status: 'needs_review'),
      sessionJson(id: 1, status: 'closed', approvedHours: '7.50'),
    ];

    final records = await backend.service.getMyAttendance(
      from: DateTime(2026, 12, 1),
      to: DateTime(2026, 12, 17),
    );

    expect([for (final r in records) r.status], [
      AttendanceSessionStatus.open,
      AttendanceSessionStatus.needsReview,
      AttendanceSessionStatus.closed,
    ]);
    expect([for (final r in records) r.isApproved], [false, false, true]);
    expect(backend.api.requests.single.url.path, '/api/attendance/me');
    expect(backend.api.requests.single.url.queryParameters, {
      'from': '2026-12-01',
      'to': '2026-12-17',
      'skip': '0',
      'limit': '200',
    });
  });

  test('own attendance reads every page', () async {
    final api = await RecordingApi.signIn((request) {
      final skip = int.parse(request.url.queryParameters['skip']!);
      return jsonReply([
        for (var id = skip; id < 250 && id < skip + 200; id++)
          sessionJson(id: id + 1, status: 'closed'),
      ]);
    });

    final records = await AttendanceService(
      apiClient: api.client,
    ).getMyAttendance();

    expect(records, hasLength(250));
    expect(api.requests, hasLength(2));
  });

  test('branch attendance reads every page and names no branch', () async {
    final api = await RecordingApi.signIn((request) {
      final skip = int.parse(request.url.queryParameters['skip']!);
      return jsonReply([
        for (var id = skip; id < 250 && id < skip + 200; id++)
          sessionJson(id: id + 1, status: 'closed'),
      ]);
    });

    final records = await AttendanceService(
      apiClient: api.client,
    ).getAttendance(from: DateTime(2026, 12, 1), to: DateTime(2026, 12, 17));

    expect(records, hasLength(250));
    expect(api.requests, hasLength(2));
    expect(api.requests.first.url.path, '/api/attendance');
    expect(api.requests.first.url.queryParameters, {
      'from': '2026-12-01',
      'to': '2026-12-17',
      'skip': '0',
      'limit': '200',
    });
  });

  test('manager can submit approved hours', () async {
    final api = await RecordingApi.signIn(
      (_) => jsonReply(sessionJson(status: 'closed', approvedHours: '7.50')),
    );

    final record = await AttendanceService(
      apiClient: api.client,
    ).approve(12, '7.50');

    expect(api.requests.single.method, 'PATCH');
    expect(api.requests.single.url.path, '/api/attendance/12/approval');
    expect(jsonDecode(api.requests.single.body), {'approved_hours': '7.50'});
    expect(record.isApproved, isTrue);
    expect(record.earnedIls, '75.00');
  });

  test('a change sends the reason and the exact time that was seen', () async {
    // The answer of the server may name any offset; the instant must stay.
    for (final (seen, sent) in [
      ('2026-12-17T20:00:00.123456+02:00', '2026-12-17T18:00:00.123456Z'),
      ('2026-12-17T18:00:00.000001Z', '2026-12-17T18:00:00.000001Z'),
    ]) {
      final api = await RecordingApi.signIn(
        (_) => jsonReply(sessionJson(status: 'closed', approvedHours: '6.25')),
      );
      final record = await AttendanceService(apiClient: api.client)
          .changeApproval(
            12,
            '6.25',
            reason: 'خطأ في الإدخال',
            seenApprovedAt: DateTime.parse(seen),
          );
      expect(api.requests.single.method, 'PATCH');
      expect(api.requests.single.url.path, '/api/attendance/12/approval');
      expect(jsonDecode(api.requests.single.body), {
        'approved_hours': '6.25',
        'reason': 'خطأ في الإدخال',
        'expected_approved_at': sent,
      });
      expect(record.approvedHours, '6.25');
    }
  });
}
