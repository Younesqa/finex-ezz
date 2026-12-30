import 'package:flutter/foundation.dart';

import 'services/transfer_service.dart';

/// Transfers issued in this session, added only after the backend confirms them.
final ValueNotifier<List<TransferView>> issuedTransfers = ValueNotifier([]);

void recordIssuedTransfer(TransferView transfer) {
  issuedTransfers.value = [
    ...issuedTransfers.value.where(
      (item) => item.transactionId != transfer.transactionId,
    ),
    transfer,
  ];
}
