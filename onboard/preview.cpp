// Independent, uncoloured PCL I-frames. Only the preview worker loads this library.
#include <pcl/point_cloud.h>
#include <pcl/point_types.h>
#include <pcl/compression/octree_pointcloud_compression.h>
#include <pcl/io/impl/entropy_range_coder.hpp>
#include <pcl/io/impl/octree_pointcloud_compression.hpp>
#include <cstring>
#include <sstream>

extern "C" int encode_preview(const float* xyz, int count, double voxel, char* out, int capacity) {
    try {
        using Cloud = pcl::PointCloud<pcl::PointXYZ>;
        Cloud::Ptr cloud(new Cloud);
        cloud->resize(count);
        for (int i = 0; i < count; ++i)
            (*cloud)[i] = pcl::PointXYZ(xyz[i*3], xyz[i*3+1], xyz[i*3+2]);

        pcl::io::OctreePointCloudCompression<pcl::PointXYZ> encoder(
            pcl::io::MANUAL_CONFIGURATION, false, .001, voxel, true, 0, false, 0);
        // Map origin stays on the same voxel boundary as the cloud grows.
        const double edge = voxel * 32768;
        encoder.defineBoundingBox(-edge, -edge, -edge, edge, edge, edge);
        std::ostringstream stream(std::ios::binary);
        encoder.encodePointCloud(cloud, stream);
        const auto data = stream.str();
        if (data.empty()) return -1;
        if (data.size() > static_cast<std::size_t>(capacity)) return 0;
        std::memcpy(out, data.data(), data.size());
        return static_cast<int>(data.size());
    } catch (...) {
        return -1;
    }
}
