    // Reuse AS2's RTAB-Map registration correction limits as a veto.
    const Eigen::Matrix4d before=keyframes_[query_idx].pose_corrected_;
    const Eigen::Matrix4d delta=before.inverse()*reg_output.pose_*before;
    if(!delta.allFinite() || delta.block<3,1>(0,3).norm()>0.2 ||
        Eigen::AngleAxisd(delta.block<3,3>(0,0)).angle()>0.10){
        std::cerr << "VETO " << query_idx << " " << match_idx << std::endl;
        return;
    }
