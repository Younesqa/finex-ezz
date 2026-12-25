import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'outgoing_transfer_screen.dart';
import 'incoming_transfer_screen.dart';
import 'transfers_archive_screen.dart';
import 'session_context.dart';

void showTransfersMenu(BuildContext context) {
  final canIssue = FinExSession.hasPermission('issue_transfers');
  final canPayout = FinExSession.hasPermission('payout_transfers');
  showModalBottomSheet<void>(
    context: context,
    backgroundColor: context.colors.surface,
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
                color: canIssue ? context.colors.brandGreen : context.colors.faint,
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
                color: canPayout ? context.colors.info : context.colors.faint,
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
                    ? context.colors.ink
                    : context.colors.faint,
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
              Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text(
                  'لا توجد صلاحيات للحوالات.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.muted),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}
