import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

/// UI demo only. Lookup, QR verification, identity upload and payout
/// must be implemented and validated by the authenticated backend.
class IncomingTransferScreen extends StatefulWidget {
  const IncomingTransferScreen({super.key});

  @override
  State<IncomingTransferScreen> createState() => _IncomingTransferScreenState();
}

class _IncomingTransferScreenState extends State<IncomingTransferScreen> {
  final _numberController = TextEditingController();
  final _identityController = TextEditingController();
  final _picker = ImagePicker();

  String _documentType = 'هوية';
  XFile? _identityPhoto;
  bool _showDemo = false;
  bool _demoPaid = false;

  bool get _validDocumentNumber {
    final value = _identityController.text.trim();
    if (_documentType == 'هوية') {
      return RegExp(r'^[0-9]{1,9}$').hasMatch(value);
    }
    return RegExp(r'^[A-Za-z0-9]+$').hasMatch(value);
  }

  @override
  void dispose() {
    _numberController.dispose();
    _identityController.dispose();
    super.dispose();
  }

  void _message(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  void _lookup() {
    final number = _numberController.text.trim();
    if (number.isEmpty) {
      _message('أدخل رقم الحوالة أولاً');
      return;
    }
    // Only the fixed demo number displays sample details. Never present
    // arbitrary user input as a successfully verified transfer.
    if (number != 'TR-DEMO-000125') {
      setState(() => _showDemo = false);
      _message('لا يوجد اتصال بالخادم. للتجربة أدخل TR-DEMO-000125');
      return;
    }
    setState(() {
      _showDemo = true;
      _demoPaid = false;
      _identityPhoto = null;
      _documentType = 'هوية';
      _identityController.clear();
    });
  }

  Future<void> _pickPhoto(ImageSource source) async {
    try {
      final photo = await _picker.pickImage(
        source: source,
        imageQuality: 75,
        maxWidth: 1600,
      );
      if (photo != null && mounted) {
        setState(() => _identityPhoto = photo);
      }
    } catch (_) {
      _message('تعذر فتح الكاميرا أو اختيار الصورة. تأكد من الأذونات.');
    }
  }

  Future<void> _choosePhoto() async {
    await showModalBottomSheet<void>(
      context: context,
      builder: (sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('التقاط صورة المستند بالكاميرا'),
              onTap: () {
                Navigator.pop(sheetContext);
                _pickPhoto(ImageSource.camera);
              },
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('اختيار صورة المستند من الجهاز'),
              onTap: () {
                Navigator.pop(sheetContext);
                _pickPhoto(ImageSource.gallery);
              },
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _confirmPayout() async {
    if (!_validDocumentNumber || _identityPhoto == null) {
      _message('أدخل رقم المستند الصحيح وأرفق صورته أولاً');
      return;
    }
    if (_demoPaid) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد صرف الحوالة'),
        content: const Text(
          'هل تريد تأكيد تسليم 1,000.00 ILS إلى يزن أحمد محمود؟\n\n'
          'هذه محاكاة فقط، ولن يتم خصم أي مبلغ أو تسجيل صرف حقيقي.',
          textAlign: TextAlign.right,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: _gold, foregroundColor: _navy),
            child: const Text('تأكيد تجريبي'),
          ),
        ],
      ),
    );
    if (confirm == true && mounted) {
      setState(() => _demoPaid = true);
      _message('تمت محاكاة الصرف فقط. لم تُرسل الهوية ولم تتغير قاعدة البيانات.');
    }
  }

  Widget _detail(String title, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 7),
    child: Row(
      children: [
        Expanded(
          child: Text(value,
            textAlign: TextAlign.left,
            style: const TextStyle(fontWeight: FontWeight.w600)),
        ),
        const SizedBox(width: 12),
        Text(title, style: const TextStyle(color: Colors.black54)),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('استلام حوالة',
          style: TextStyle(fontWeight: FontWeight.bold)),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text('البحث عن الحوالة',
            textAlign: TextAlign.right,
            style: TextStyle(fontSize: 20,
              fontWeight: FontWeight.bold, color: _navy)),
          const SizedBox(height: 8),
          const Text(
            'أدخل رقم الحوالة أو امسح QR للتحقق من الخادم. '
            'للتجربة فقط استخدم TR-DEMO-000125.',
            textAlign: TextAlign.right,
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _numberController,
            textDirection: TextDirection.ltr,
            decoration: InputDecoration(
              labelText: 'رقم الحوالة',
              prefixIcon: const Icon(Icons.confirmation_number_outlined),
              filled: true,
              fillColor: Colors.white,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12)),
            ),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: () => _message(
              'مسح QR والتحقق من الرمز يحتاجان ربط Backend وماسح QR.'),
            icon: const Icon(Icons.qr_code_scanner),
            label: const Text('مسح QR Code'),
            style: OutlinedButton.styleFrom(
              foregroundColor: _navy,
              padding: const EdgeInsets.symmetric(vertical: 14)),
          ),
          const SizedBox(height: 12),
          SizedBox(
            height: 52,
            child: ElevatedButton.icon(
              onPressed: _lookup,
              icon: const Icon(Icons.search),
              label: const Text('بحث وتحقق',
                style: TextStyle(fontWeight: FontWeight.bold)),
              style: ElevatedButton.styleFrom(
                backgroundColor: _gold, foregroundColor: _navy),
            ),
          ),
          const SizedBox(height: 20),
          if (!_showDemo)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(22),
                child: Column(
                  children: [
                    const Icon(Icons.verified_user_outlined,
                      size: 44, color: _navy),
                    const SizedBox(height: 12),
                    const Text('بيانات المستفيد مخفية',
                      style: TextStyle(fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    const Text(
                      'تظهر بيانات الحوالة الحقيقية فقط بعد تحقق الخادم '
                      'من الرقم أو QR وصلاحيات الموظف.',
                      textAlign: TextAlign.center),
                  ],
                ),
              ),
            )
          else ...[
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    const Text('بيانات حوالة تجريبية',
                      style: TextStyle(fontWeight: FontWeight.bold,
                        color: _navy, fontSize: 17)),
                    const SizedBox(height: 6),
                    _detail('رقم الحوالة', 'TR-DEMO-000125'),
                    _detail('المرسل', 'أحمد محمود'),
                    _detail('المستفيد', 'يزن أحمد محمود'),
                    _detail('رقم الجوال', '059XXXXXXX'),
                    _detail('فرع الاستلام', 'رام الله'),
                    _detail('المبلغ للاستلام', '1,000.00 ILS'),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text('التحقق من هوية المستفيد',
                      textAlign: TextAlign.right,
                      style: TextStyle(fontWeight: FontWeight.bold,
                        fontSize: 17, color: _navy)),
                    const SizedBox(height: 14),
                    DropdownButtonFormField<String>(
                      value: _documentType,
                      decoration: const InputDecoration(
                        labelText: 'نوع المستند *',
                        border: OutlineInputBorder(),
                      ),
                      items: const [
                        DropdownMenuItem(value: 'هوية', child: Text('هوية')),
                        DropdownMenuItem(value: 'جواز سفر', child: Text('جواز سفر')),
                      ],
                      onChanged: _demoPaid ? null : (value) {
                        if (value == null) return;
                        setState(() {
                          _documentType = value;
                          _identityController.clear();
                          _identityPhoto = null;
                        });
                      },
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _identityController,
                      enabled: !_demoPaid,
                      textAlign: TextAlign.right,
                      keyboardType: _documentType == 'هوية'
                          ? TextInputType.number
                          : TextInputType.text,
                      inputFormatters: _documentType == 'هوية'
                          ? [FilteringTextInputFormatter.digitsOnly,
                              LengthLimitingTextInputFormatter(9)]
                          : [FilteringTextInputFormatter.allow(
                              RegExp(r'[A-Za-z0-9]'))],
                      decoration: InputDecoration(
                        labelText: _documentType == 'هوية'
                            ? 'رقم الهوية *'
                            : 'رقم جواز السفر *',
                        helperText: _documentType == 'هوية'
                            ? 'أرقام إنجليزية فقط، بحد أقصى 9 أرقام'
                            : 'أحرف إنجليزية وأرقام فقط',
                        border: const OutlineInputBorder(),
                      ),
                      onChanged: (_) => setState(() {}),
                    ),
                    const SizedBox(height: 14),
                    Text(_documentType == 'هوية' ? 'صورة الهوية *' : 'صورة جواز السفر *',
                      textAlign: TextAlign.right,
                      style: TextStyle(fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    if (_identityPhoto != null) ...[
                      ClipRRect(
                        borderRadius: BorderRadius.circular(10),
                        child: Image.file(
                          File(_identityPhoto!.path),
                          height: 160,
                          fit: BoxFit.contain,
                        ),
                      ),
                      const SizedBox(height: 8),
                    ],
                    OutlinedButton.icon(
                      onPressed: _demoPaid ? null : _choosePhoto,
                      icon: const Icon(Icons.add_a_photo_outlined),
                      label: Text(_identityPhoto == null
                        ? 'إرفاق صورة المستند'
                        : 'تغيير صورة المستند'),
                    ),
                    const SizedBox(height: 16),
                    if (_demoPaid)
                      const Text(
                        'تمت محاكاة الصرف. هذه الحوالة التجريبية غير قابلة '
                        'للصرف مرة ثانية داخل هذه الشاشة.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: Colors.green,
                          fontWeight: FontWeight.bold))
                    else
                      SizedBox(
                        height: 50,
                        child: ElevatedButton(
                          onPressed: _validDocumentNumber
                              && _identityPhoto != null
                            ? _confirmPayout : null,
                          style: ElevatedButton.styleFrom(
                            backgroundColor: _gold, foregroundColor: _navy),
                          child: const Text('صرف الحوالة',
                            style: TextStyle(fontWeight: FontWeight.bold)),
                        ),
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'نموذج واجهة فقط: لا تُرفع صورة الهوية ولا تُنفّذ حركة مالية. '
              'يجب أن يتحقق Backend من الهوية والصلاحيات ورصيد الصندوق '
              'ويمنع الصرف المكرر قبل الاعتماد الفعلي.',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 11, color: Colors.black54)),
          ],
        ],
      ),
    );
  }
}
