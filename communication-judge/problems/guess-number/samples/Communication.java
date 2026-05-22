// Communication.java - 合并版示例选手代码（Java）
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintWriter;
import java.util.StringTokenizer;

public class Communication {
    public static void main(String[] args) throws Exception {
        String role = args.length > 0 ? args[0].toLowerCase() : "alice";
        if (role.contains("bob")) {
            bobMain();
        } else {
            aliceMain();
        }
    }

    private static void aliceMain() throws Exception {
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        PrintWriter pw = new PrintWriter(System.out, true);

        StringTokenizer st = new StringTokenizer(br.readLine());
        long n = Long.parseLong(st.nextToken());
        long x = Long.parseLong(st.nextToken());

        int maxBits = 0;
        long t = 1;
        while (t < n) {
            t <<= 1;
            maxBits++;
        }
        if (n == 1) maxBits = 0;

        for (int i = maxBits - 1; i >= 0; i--) {
            pw.println("BIT " + ((x >> i) & 1L));
        }
        pw.println("DONE");
    }

    private static void bobMain() throws Exception {
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        PrintWriter pw = new PrintWriter(System.out, true);

        StringTokenizer st = new StringTokenizer(br.readLine());
        Long.parseLong(st.nextToken());
        Integer.parseInt(st.nextToken());

        long x = 0;
        String line;
        while ((line = br.readLine()) != null) {
            if (line.equals("DONE")) break;
            if (line.length() == 5 && line.startsWith("BIT ")) {
                char c = line.charAt(4);
                if (c == '0' || c == '1') {
                    x = (x << 1) | (c - '0');
                }
            }
        }
        pw.println("GUESS " + x);
    }
}
