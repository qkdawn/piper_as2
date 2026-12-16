// Independent official localization trial. No Nav2 controller or TF publisher.
#include <rtabmap/core/Rtabmap.h>
#include <rtabmap/core/SensorData.h>
#include <rtabmap/core/Statistics.h>
#include <rtabmap/utilite/ULogger.h>
#include <iostream>
#include <chrono>
#include <fstream>

using namespace rtabmap;
int main(int argc, char** argv) {
    if (argc != 3) return 2;
    ULogger::setLevel(ULogger::kError);
    cv::setNumThreads(1);
    std::ifstream f(argv[2], std::ios::binary | std::ios::ate);
    auto bytes = static_cast<long>(f.tellg());
    if (bytes < 360 || bytes%12 || bytes>12000000) return 3;
    f.seekg(0);
    cv::Mat scan(1, bytes/12, CV_32FC3);
    if (!f.read(reinterpret_cast<char*>(scan.data),bytes) || !cv::checkRange(scan)) return 4;
    auto start = std::chrono::steady_clock::now();
    Rtabmap slam;
    slam.init({{"Mem/IncrementalMemory","false"},{"Mem/LocalizationReadOnly","true"},
               {"Mem/InitWMWithAllNodes","true"},{"RGBD/StartAtOrigin","false"},
               {"RGBD/ProximityBySpace","true"},{"Reg/Force3DoF","true"},
               {"Reg/Strategy","1"},{"Kp/MaxFeatures","-1"},{"Optimizer/Strategy","1"}}, argv[1]);
    slam.setInitialPose(Transform());
    if (!slam.getLastLocalizationPose().isNull()) return 5;
    SensorData frame(LaserScan(scan, scan.cols, 0.f, LaserScan::kXYZ),
                     cv::Mat(),cv::Mat(),CameraModel(),0,1.);
    // Identity is the first local LIO odometry sample. Never supply a map prior.
    if (!slam.process(frame, Transform::getIdentity(),.001f,.0001f)) return 6;
    auto pose = slam.getLastLocalizationPose();
    int loop = slam.getLoopClosureId();
    int local = slam.getStatistics().proximityDetectionId();
    auto seconds = std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
    std::cout << "result " << seconds << ' ' << loop << ' ' << local;
    if (!pose.isNull() && (loop>0 || local>0))
        std::cout << ' ' << pose.x() << ' ' << pose.y() << ' ' << pose.theta();
    std::cout << std::endl;
    slam.close(false);
}
