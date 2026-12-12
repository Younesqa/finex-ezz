import 'package:flutter/material.dart';
import 'outgoing_transfer_screen.dart';
import 'incoming_transfer_screen.dart';
import 'transfers_archive_screen.dart';

void showTransfersMenu(BuildContext context) {
  showModalBottomSheet<void>(
    context: context,
    backgroundColor: Colors.white,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
    ),
    builder: (sheetContext) => SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('الحوالات المالية',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 20)),
            const SizedBox(height: 15),
            ListTile(
              leading: const Icon(Icons.north_east, color: Color(0xFF00643D)),
              title: const Text('حوالة صادرة'),
              onTap: () {
                Navigator.pop(sheetContext);
                Navigator.push(context, MaterialPageRoute(
                  builder: (_) => const OutgoingTransferScreen(),
                ));
              },
            ),
            ListTile(
              leading: const Icon(Icons.south_west, color: Colors.blue),
              title: const Text('حوالة واردة'),
              onTap: () {
                Navigator.pop(sheetContext);
                Navigator.push(context, MaterialPageRoute(
                  builder: (_) => const IncomingTransferScreen(),
                ));
              },
            ),
            ListTile(
              leading: const Icon(Icons.archive_outlined, color: Color(0xFF001329)),
              title: const Text('أرشيف الحوالات'),
              onTap: () {
                Navigator.pop(sheetContext);
                Navigator.push(context, MaterialPageRoute(
                  builder: (_) => const TransfersArchiveScreen(),
                ));
              },
            ),
          ],
        ),
      ),
    ),
  );
}
