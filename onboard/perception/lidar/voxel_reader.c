// Foxy on AS2 lacks this message. Keep SDK DDS separate from both ROS ABIs.
#include <dds/dds.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <unistd.h>
#include "voxel.h"

int main(void) {
    if (prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() == 1) return 1;
    dds_entity_t p = dds_create_participant(0, NULL, NULL);
    dds_entity_t t = dds_create_topic(p, &unitree_go_msg_dds__VoxelMapCompressed__desc,
                                      "rt/utlidar/voxel_map_compressed", NULL, NULL);
    dds_entity_t r = dds_create_reader(p, t, NULL, NULL);
    if (r < 0) return 1;
    for (;;) {
        void *sample = NULL;
        dds_sample_info_t info;
        int count = dds_take(r, &sample, &info, 1, 1);
        if (count < 0) return 2;
        if (!count) {
            dds_sleepfor(DDS_MSECS(5));
            continue;
        }
        unitree_go_msg_dds__VoxelMapCompressed_ *m = sample;
        if (info.valid_data && m->src_size == 77824 && m->width[0] == 128 &&
            m->width[1] == 128 && m->width[2] == 38 && m->data._length > 0 &&
            m->data._length <= 77824 + 77824/255 + 16 &&
            m->resolution > 0.049999 && m->resolution < 0.050001 &&
            strcmp(m->frame_id, "odom") == 0) {
            fwrite(&m->stamp, 8, 1, stdout);
            fwrite(m->origin, 8, 3, stdout);
            fwrite(&m->data._length, 4, 1, stdout);
            fwrite(m->data._buffer, 1, m->data._length, stdout);
            if (fflush(stdout) || ferror(stdout)) return 3;
        }
        dds_return_loan(r, &sample, 1);
    }
}
