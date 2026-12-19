import 'package:flutter/material.dart';

import 'outgoing_transfer_screen.dart';
import 'incoming_transfer_screen.dart';
import 'transfers_archive_screen.dart';
import 'session_context.dart';

void showTransfersMenu(BuildContext context) {
  final canIssue = FinExSession.hasPermission('issue_transfers');
  final canPayout = FinExSession.hasPermission('payout_transfers');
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
            const Text(
              'الحوالات المالية',
              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 20),
            ),
            const SizedBox(height: 15),
            ListTile(
              enabled: canIssue,
              leading: Icon(
                Icons.north_east,
                color: canIssue ? const Color(0xFF00643D) : Colors.black38,
              ),
              title: const Text('حوالة صادرة'),
              onTap: canIssue
                  ? () {
                      Navigator.pop(sheetContext);
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const OutgoingTransferScreen(),
                        ),
                      );
                    }
                  : null,
            ),
            ListTile(
              enabled: canPayout,
              leading: Icon(
                Icons.south_west,
                color: canPayout ? Colors.blue : Colors.black38,
              ),
              title: const Text('حوالة واردة'),
              onTap: canPayout
                  ? () {
                      Navigator.pop(sheetContext);
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const IncomingTransferScreen(),
                        ),
                      );
                    }
                  : null,
            ),
            ListTile(
              enabled: canIssue || canPayout,
              leading: Icon(
                Icons.archive_outlined,
                color: canIssue || canPayout
                    ? const Color(0xFF001329)
                    : Colors.black38,
              ),
              title: const Text('أرشيف الحوالات'),
              onTap: canIssue || canPayout
                  ? () {
                      Navigator.pop(sheetContext);
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const TransfersArchiveScreen(),
                        ),
                      );
                    }
                  : null,
            ),
            if (!canIssue && !canPayout)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text(
                  'لا توجد صلاحيات للحوالات.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Colors.black54),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}
