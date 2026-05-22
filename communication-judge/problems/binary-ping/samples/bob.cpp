#include <cstdint>
#include <iostream>
#include <sstream>
#include <string>

static void write_frame(const std::string& payload) {
    uint32_t le = static_cast<uint32_t>(payload.size());
    unsigned char hdr[4] = {
        static_cast<unsigned char>(le & 0xff),
        static_cast<unsigned char>((le >> 8) & 0xff),
        static_cast<unsigned char>((le >> 16) & 0xff),
        static_cast<unsigned char>((le >> 24) & 0xff),
    };
    std::cout.write(reinterpret_cast<char*>(hdr), 4);
    if (!payload.empty()) std::cout.write(payload.data(), (std::streamsize)payload.size());
    std::cout.flush();
}

static std::string read_frame() {
    unsigned char hdr[4];
    if (!std::cin.read(reinterpret_cast<char*>(hdr), 4)) return {};
    uint32_t le = (uint32_t)hdr[0]
                | ((uint32_t)hdr[1] << 8)
                | ((uint32_t)hdr[2] << 16)
                | ((uint32_t)hdr[3] << 24);
    std::string buf(le, '\0');
    if (le > 0) std::cin.read(buf.data(), le);
    return buf;
}

int main() {
    std::string secret = read_frame();
    for (int r = 1; r <= 3; ++r) {
        std::string tag = read_frame();
        std::ostringstream out;
        out << "B" << r << ":" << tag;
        write_frame(out.str());
    }
    write_frame("DONE:" + secret);
    return 0;
}
