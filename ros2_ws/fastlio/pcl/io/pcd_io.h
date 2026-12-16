#pragma once
#include <stdexcept>
#include <string>

// The offline build does not ship VTK/OpenNI. Never silently accept a save.
namespace pcl {
struct PCDWriter {
  template<class T> int writeBinary(const std::string &, const T &) {
    throw std::runtime_error("PCD saving disabled in offline FAST-LIO");
  }
};
}
