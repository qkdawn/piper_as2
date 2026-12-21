// OpenVINS standalone adapter. One process per recording, no ROS publishers.
#include <cmath>
#include <cstring>
#include "cam/CamEqui.h"
#include <cstdio>
#include <unistd.h>
#include "core/VioManager.h"
#include "state/State.h"
#include "state/StateHelper.h"
#include "utils/sensor_data.h"
#include "utils/print.h"

int main(int argc, char **argv) {
    const bool calibrate = argc == 2 && std::strcmp(argv[1], "--fisheye") == 0;
    if (argc != 1 && !calibrate) return 1;
    // Keep native library diagnostics out of the result stream.
    FILE *reply = fdopen(dup(STDOUT_FILENO), "wb");
    if (!reply || dup2(STDERR_FILENO, STDOUT_FILENO) < 0) return 1;
    ov_core::Printer::setPrintLevel(ov_core::Printer::WARNING);
    // fx fy cx cy, T_body_from_optical (row-major 3x4), initial offset in s.
    double h[17];
    if (fread(h, sizeof(h), 1, stdin) != 1) return 2;
    ov_msckf::VioManagerOptions options;
    options.state_options.do_calib_camera_timeoffset = true;
    options.state_options.do_calib_camera_intrinsics = calibrate;
    options.state_options.do_calib_camera_pose = calibrate;
    options.use_stereo = options.init_options.use_stereo = false;
    options.use_aruco = false;
    options.use_multi_threading_subs = false;
    options.calib_camimu_dt = options.init_options.calib_camimu_dt = h[16];
    // FAST-LIO receives calibrated SI measurements in the lidar body frame.
    options.vec_dw << 1,0,0,1,0,1;
    options.vec_da = options.vec_dw;
    options.vec_tg.setZero();
    options.q_ACCtoIMU << 0,0,0,1;
    options.q_GYROtoIMU = options.q_ACCtoIMU;
    std::shared_ptr<ov_core::CamBase> camera;
    Eigen::VectorXd k(8), ext(7);
    k << h[0],h[1],h[2],h[3],0,0,0,0;
    if (calibrate) {
        if (fread(k.data()+4, sizeof(double), 4, stdin) != 4) return 2;
        camera = std::make_shared<ov_core::CamEqui>(1280,720);
    } else {
        camera = std::make_shared<ov_core::CamRadtan>(1280,720);
    }
    camera->set_value(k);
    Eigen::Map<Eigen::Matrix<double,3,4,Eigen::RowMajor>> mount(h+4);
    Eigen::Matrix3d R = mount.leftCols<3>().transpose();
    ext.head<4>() = ov_core::rot_2_quat(R);
    ext.tail<3>() = -R * mount.col(3);
    options.camera_intrinsics[0] = options.init_options.camera_intrinsics[0] = camera;
    options.camera_extrinsics[0] = options.init_options.camera_extrinsics[0] = ext;
    ov_msckf::VioManager vio(options);
    cv::Mat mask(720,1280,CV_8UC1);
    if (fread(mask.data, mask.total(), 1, stdin) != 1) return 3;
    while (true) {
        double stamp;
        size_t size = fread(&stamp, 1, sizeof(stamp), stdin);
        if (!size && feof(stdin)) break;
        uint32_t count;
        if (size != sizeof(stamp) || fread(&count,sizeof(count),1,stdin)!=1) return 4;
        for (uint32_t i=0; i<count; ++i) {
            double row[7];
            if (fread(row,sizeof(row),1,stdin)!=1) return 5;
            ov_core::ImuData imu;
            imu.timestamp = row[0];
            imu.wm = Eigen::Map<Eigen::Vector3d>(row+1);
            imu.am = Eigen::Map<Eigen::Vector3d>(row+4);
            vio.feed_measurement_imu(imu);
        }
        cv::Mat image(720,1280,CV_8UC1);
        if (fread(image.data,image.total(),1,stdin)!=1) return 6;
        ov_core::CameraData frame;
        frame.timestamp = stamp;
        frame.sensor_ids = {0};
        frame.images = {image};
        frame.masks = {mask};
        vio.feed_measurement_camera(frame);
        const auto state = vio.get_state();
        const auto dt = state->_calib_dt_CAMtoIMU;
        const double variance = ov_msckf::StateHelper::get_marginal_covariance(state, {dt})(0,0);
        const double result[] = {vio.initialized() ? 1.0 : 0.0, dt->value()(0), std::sqrt(variance)};
        if (fwrite(result,sizeof(result),1,reply)!=1) return 7;
        if (calibrate) {
            // OpenVINS stores IMU in camera coordinates. Export the inverse as xyz, xyzw.
            const auto pose = state->_calib_IMUtoCAM.at(0);
            const Eigen::Matrix3d body_from_camera = pose->Rot().transpose();
            Eigen::Matrix<double,15,1> geometry;
            geometry.head<8>() = state->_cam_intrinsics.at(0)->value();
            geometry.segment<3>(8) = -body_from_camera * pose->pos();
            geometry.tail<4>() = Eigen::Quaterniond(body_from_camera).coeffs();
            if (fwrite(geometry.data(), sizeof(double), 15, reply)!=15) return 7;
        }
        if (fflush(reply)) return 7;
    }
    return fclose(reply) == 0 ? 0 : 8;
}
