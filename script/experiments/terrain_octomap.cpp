// Offline only. Input from terrain_replay.py (little-endian). No ROS interfaces.
#include <octomap/OcTree.h>
#include "patchwork/patchworkpp.h"
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace octomap;
namespace {
constexpr double resolution = .05;
constexpr int w=294, h=296;
constexpr double xmin=-3.5, ymin=-2.5;

template<class T>
void readBlock(std::istream& in, T* dst, size_t n) {
    in.read(reinterpret_cast<char*>(dst), sizeof(T)*n);
    if (!in) throw std::runtime_error("Truncated replay");
}

void integrate(std::istream& in, patchwork::PatchWorkpp& segmenter, OcTree& tree,
               std::vector<bool>& support) {
    uint32_t n;
    double origin[3];
    readBlock(in, &n, 1);
    readBlock(in, origin, 3);
    if (!n || n > 1000000) throw std::runtime_error("Invalid frame size");
    std::vector<float> xyz(3*n);
    std::vector<uint8_t> dynamic(n), ground(n);
    readBlock(in, xyz.data(), xyz.size());
    readBlock(in, dynamic.data(), n);
    Eigen::MatrixXf local(n, 3);
    for (uint32_t i=0; i<n; ++i)
        for (int j=0; j<3; ++j)
            local(i,j) = xyz[3*i+j] - origin[j];
    if (!local.allFinite()) throw std::runtime_error("Invalid point");
    // Preserve original indexing and the ground estimator's full per-scan input.
    segmenter.estimateGround(local);
    const auto ids = segmenter.getGroundIndices();
    for (auto i : ids) ground.at(i) = 1;

    point3d sensor(origin[0], origin[1], origin[2]);
    KeySet freeCells, occupied;
    KeyRay ray;
    for (uint32_t i=0; i<n; ++i) {
        const float range = local.row(i).norm();
        if (dynamic[i] || range <= .27 || range >= 12.) continue;
        point3d end(xyz[3*i], xyz[3*i+1], xyz[3*i+2]);
        if (!tree.computeRayKeys(sensor, end, ray))
            throw std::runtime_error("Ray outside tree");
        freeCells.insert(ray.begin(), ray.end());
        if (!ground[i]) {
            occupied.insert(tree.coordToKey(end));
        } else {
            int x = std::floor((end.x()-xmin)/resolution);
            int y = std::floor((end.y()-ymin)/resolution);
            if (x>=0 && x<w && y>=0 && y<h) support[y*w+x] = true;
        }
    }
    // One update per key per frame. Endpoints take precedence over free rays.
    for (const auto& key : freeCells)
        if (!occupied.count(key)) tree.updateNode(key, false, true);
    for (const auto& key : occupied) tree.updateNode(key, true, true);
}

// Project the office map extent in the same world coordinates as the CMU trial.
// Unobserved columns stay unknown. Free cells do not certify full vertical clearance.
void project(const OcTree& tree, double low, double high, const std::string& name,
             const std::vector<bool>* support=nullptr) {
    std::ofstream out(name+".pgm", std::ios::binary);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out << "P5\n" << w << ' ' << h << "\n255\n";
    for (int j=h-1; j>=0; --j) {
        for (int i=0; i<w; ++i) {
            int value = 127;
            for (double z=resolution/2; z<=high; z+=resolution) {
                if (z<low) continue;
                auto node = tree.search((i+.5)*resolution+xmin, (j+.5)*resolution+ymin, z);
                if (!node) continue;
                if (tree.isNodeOccupied(node)) { value=0; break; }
                value=254;
            }
            if (value==254 && support && !(*support)[j*w+i]) value = 127;
            out.put(static_cast<char>(value));
        }
    }
    out.close();
    std::ofstream yaml(name+".yaml");
    yaml.exceptions(std::ios::badbit | std::ios::failbit);
    yaml << "image: " << name << ".pgm\nmode: trinary\nresolution: " << resolution
         << "\norigin: [" << xmin << ", " << ymin << ", 0.0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n";
    yaml.close();
}
}

int main(int argc, char** argv) try {
    if (argc!=2) throw std::runtime_error("Usage: terrain_octomap office.bin");
    std::ifstream input(argv[1], std::ios::binary);
    char magic[4];
    uint32_t frames;
    readBlock(input, magic, 4);
    readBlock(input, &frames, 1);
    if (std::string(magic,4)!="AS2T" || !frames) throw std::runtime_error("Invalid header");
    patchwork::Params p;
    p.sensor_height=.41; p.min_range=.08; p.max_range=12;
    p.enable_RNR=false; p.th_dist=.05; p.th_seeds=.05;
    patchwork::PatchWorkpp segmenter(p);
    OcTree tree(resolution);
    std::vector<bool> support(w*h);
    for (uint32_t i=0; i<frames; ++i) {
        integrate(input, segmenter, tree, support);
        if ((i+1)%100==0) std::cout << i+1 << '/' << frames << std::endl;
    }
    if (input.peek()!=EOF) throw std::runtime_error("Unexpected trailing frames");
    tree.updateInnerOccupancy();
    if (!tree.write("office.ot")) throw std::runtime_error("Cannot save tree");
    project(tree, .10, 1.20, "office-static");
    project(tree, .065, .62, "office-low");
    project(tree, .10, 1.20, "office-support", &support);
    return 0;
} catch (const std::exception& error) {
    std::cerr << error.what() << std::endl;
    return 1;
}
