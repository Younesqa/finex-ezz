import 'package:timezone/data/latest.dart' as tz_data;
import 'package:timezone/timezone.dart' as tz;

/// Attendance is shown in the time zone of the branches, whatever the device
/// uses. The server's date filters are days in the same zone.
final tz.Location _hebron = () {
  tz_data.initializeTimeZones();
  return tz.getLocation('Asia/Hebron');
}();

DateTime toHebron(DateTime value) => tz.TZDateTime.from(value, _hebron);

/// The current day in Hebron, as a plain date.
DateTime hebronToday() {
  final now = toHebron(DateTime.now());
  return DateTime(now.year, now.month, now.day);
}

/// A plain date, not an instant: no conversion.
String formatDate(DateTime value) =>
    '${_two(value.day)}/${_two(value.month)}/${value.year}';

String formatHebronDate(DateTime value) => formatDate(toHebron(value));

String formatHebronTime(DateTime value) {
  final time = toHebron(value);
  return '${_two(time.hour)}:${_two(time.minute)}';
}

String formatHebronDateTime(DateTime value) =>
    '${formatHebronDate(value)} ${formatHebronTime(value)}';

String _two(int value) => value.toString().padLeft(2, '0');
