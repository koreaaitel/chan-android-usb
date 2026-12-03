package dev.clawcall.usbsms;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

/** WAP MMS 1.2 M-Send.req containing exactly one UTF-8 text/plain part. */
final class LmsPdu {
    private LmsPdu() {}

    static boolean validId(String id) {
        return id != null && id.matches("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");
    }

    static byte[] compose(String id, String number, String body) {
        ByteArrayOutputStream pdu = new ByteArrayOutputStream();
        octets(pdu, 0x8c, 0x80, 0x98); // Message-Type: M-Send.req, Transaction-ID
        text(pdu, id);
        octets(pdu, 0x8d, 0x92, 0x89, 1, 0x81); // MMS version 1.2, insert-address From
        octets(pdu, 0x97); // To
        text(pdu, number + "/TYPE=PLMN");
        octets(pdu, 0x8a, 0x80, 0x8f, 0x81); // Personal message class, normal priority
        octets(pdu, 0x84, 0xa3); // Content-Type: application/vnd.wap.multipart.mixed

        byte[] part = body.getBytes(StandardCharsets.UTF_8);
        byte[] headers = {3, (byte) 0x83, (byte) 0x81, (byte) 0xea}; // text/plain; charset=UTF-8
        uintvar(pdu, 1);
        uintvar(pdu, headers.length);
        uintvar(pdu, part.length);
        pdu.write(headers, 0, headers.length);
        pdu.write(part, 0, part.length);
        return pdu.toByteArray();
    }

    private static void text(ByteArrayOutputStream out, String text) {
        byte[] bytes = text.getBytes(StandardCharsets.US_ASCII);
        out.write(bytes, 0, bytes.length);
        out.write(0);
    }

    private static void octets(ByteArrayOutputStream out, int... bytes) {
        for (int value : bytes) out.write(value);
    }

    private static void uintvar(ByteArrayOutputStream out, int value) {
        int position = 0;
        while ((value >>> (position + 7)) != 0) position += 7;
        while (position > 0) {
            out.write(((value >>> position) & 0x7f) | 0x80);
            position -= 7;
        }
        out.write(value & 0x7f);
    }
}
