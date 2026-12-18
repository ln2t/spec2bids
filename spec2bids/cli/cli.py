import argparse
import subprocess
import json
from glob import glob
import os
import tempfile
import shutil


# Metadata removed from every output when anonymization is on (the default).
# It mirrors what dcm2niix drops from BIDS sidecars with "-ba y" (the dcm2bids
# setting used in the lab), plus the NIfTI-MRS equivalents of those fields.
ANONYMIZED_KEYS = [
    # Identity (dcm2niix -ba y; NIfTI-MRS PatientDoB)
    "PatientName", "PatientID", "PatientBirthDate", "PatientDoB",
    "AccessionNumber", "ReferringPhysicianName",
    # Demographics (dcm2niix -ba y)
    "PatientSex", "PatientAge", "PatientSize", "PatientWeight",
    # DICOM identifiers (dcm2niix -ba y)
    "StudyInstanceUID", "SeriesInstanceUID", "StudyID",
    # Acquisition date (dcm2niix -ba y; NIfTI-MRS AcquisitionStartTime holds the date)
    "AcquisitionDateTime", "AcquisitionStartTime",
    # Path to the original raw file (removed by spec2nii --anon)
    "OriginalFile",
]


def parse_args():
    # parse CLI arguments
    parser = argparse.ArgumentParser(description="Convert MRS data to BIDS using spec2nii")
    parser.add_argument("-p", "--participant", nargs="?", type=str, help="Participant label, e.g. '042' for sub-042")
    parser.add_argument("-d", "--directory", nargs="?", type=str, help="Directory to MRS data for the selected participant")
    parser.add_argument("-s", "--session", type=str, help="Optional session label")
    parser.add_argument("-c", "--config", nargs="?", type=str, help="Path to configuration file in .json format")
    parser.add_argument("-o", "--output_dir", nargs="?", type=str, help="Path output directory")
    return parser.parse_args()


def read_config_file(config_file):
    with open(config_file, "r") as fp:
        config = json.load(fp)
    config["spec2nii_args"] = config.get("spec2nii_args", "-h")
    # Anonymize outputs unless the config explicitly sets "anonymize": false
    config["anonymize"] = config.get("anonymize", True)
    return config


def list_mrs_files(mrs_directory):
    all_items = glob(os.path.join(mrs_directory, "*"))
    # Filter out directories, only return files
    return [item for item in all_items if os.path.isfile(item)]


def run_subcommand(command, verbosity=False):
    result = subprocess.run(command.split(' '), capture_output=True, text=True)
    if verbosity:
        print("stdout:", result.stdout)
        if result.returncode != 0:
            print("An error occurred:", result.stderr)
        else:
            print("Command executed successfully:", result.stdout)


def safe_move(src, dst):
    """Move file handling cross-device links and permission issues.
    
    Uses copyfile + remove to avoid cross-device link errors
    and permission issues when copying file metadata on NFS volumes.
    """
    try:
        # Try simple rename first (fastest, works on same filesystem)
        os.rename(src, dst)
    except OSError:
        # Cross-device or other issue - copy content only, then remove source
        shutil.copyfile(src, dst)
        os.remove(src)


def _strip_keys(metadata, keys):
    """Return a copy of a (possibly nested) dict without the given keys."""
    if isinstance(metadata, dict):
        return {k: _strip_keys(v, keys) for k, v in metadata.items() if k not in keys}
    if isinstance(metadata, list):
        return [_strip_keys(v, keys) for v in metadata]
    return metadata


def anonymize_json(json_file, keys=ANONYMIZED_KEYS):
    """Remove identifying keys from a JSON sidecar, in place."""
    if not os.path.isfile(json_file):
        return
    with open(json_file, "r") as fp:
        metadata = json.load(fp)
    with open(json_file, "w") as fp:
        json.dump(_strip_keys(metadata, keys), fp, indent=4)


def anonymize_nifti_mrs(nii_file, keys=ANONYMIZED_KEYS):
    """Remove identifying keys from the NIfTI-MRS header extension, in place."""
    from nifti_mrs.nifti_mrs import NIFTI_MRS
    from spec2nii.anonymise import anon_nifti_mrs

    img = anon_nifti_mrs(NIFTI_MRS(nii_file), extra_keys=list(keys))
    img.save(nii_file)


def get_custom_entities(config, json_file):
    with open(json_file, "r") as fp:
        metadata = json.load(fp)

    matches = []
    for description in config["descriptions"]:
        description_is_matching = True
        for criteria_key in description["criteria"].keys():
            if criteria_key in metadata.keys():
                if not metadata[criteria_key] == description["criteria"][criteria_key]:
                    description_is_matching = False
            else:
                raise ValueError(f"Criteria key in config file named {criteria_key} is invalid.")

        if description_is_matching:
            # Only append if custom_entities exists
            matches.append(description.get("custom_entities"))

    # Remove None values from matches
    matches = [m for m in matches if m is not None]
    custom_entities = None

    if len(matches) == 0:
        # No custom_entities found, return None
        return None
    elif len(matches) == 1:
        custom_entities = matches[0]
    elif len(matches) > 1:
        raise ValueError(f"More that one matching file found, check your config file.")

    return custom_entities


def main():
    args = parse_args()

    output_dir = args.output_dir
    sub = args.participant
    ses = args.session

    config = read_config_file(args.config)
    mrs_files = list_mrs_files(args.directory)

    output_dir = os.path.join(output_dir, f"sub-{sub}")
    if ses:
        output_dir = os.path.join(output_dir, f"ses-{ses}")
    output_dir = os.path.join(output_dir, "mrs")

    if not os.path.isdir(output_dir):
        os.makedirs(output_dir, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # Create a mapping from output files to original files
        file_mapping = {}
        for mrs_file in mrs_files:
            print(f"Processing file {mrs_file}")
            command = f"spec2nii {config['manufacturer']} -j --anon -o {tmp_dir} {mrs_file}"
            
            # Get list of files before processing
            files_before = set(glob(os.path.join(tmp_dir, "*")))
            
            run_subcommand(command)
            
            # Get list of files after processing
            files_after = set(glob(os.path.join(tmp_dir, "*")))
            
            # Find the newly generated files and map them to the original
            new_files = files_after - files_before
            for generated_file in new_files:
                if generated_file.endswith(".nii.gz"):
                    file_mapping[generated_file] = mrs_file

        for file in glob(os.path.join(tmp_dir, "*")):
            if file.endswith(".nii.gz"):
                mrs_tmp = file
                json_tmp = file.replace(".nii.gz", ".json")

                custom_entities = get_custom_entities(config, json_tmp)

                # Like dcm2niix "-ba y": strip identifying metadata before
                # anything is written to the BIDS output directory.
                if config["anonymize"]:
                    anonymize_nifti_mrs(mrs_tmp)
                    anonymize_json(json_tmp)
                session_string = f"ses-{ses}_" if ses else ""
                suffix = "_mrsref" if mrs_tmp.endswith("_ref.nii.gz") else "_svs"


                # Build filename, omitting custom_entities if None and preventing double underscores
                if custom_entities:
                    mrs_fn = f"sub-{sub}_{session_string}{custom_entities}{suffix}.nii.gz"
                else:
                    # Remove trailing underscore if session_string is empty or ends with _
                    base = f"sub-{sub}_{session_string}{suffix}.nii.gz"
                    # Replace any double underscores with single
                    mrs_fn = base.replace("__", "_")
                json_fn = mrs_fn.replace(".nii.gz", ".json")

                print(f"Writing {mrs_fn} and corresponding json file...")

                # Get the original MRS file first
                original_mrs_file = file_mapping.get(mrs_tmp)
                # Skip renaming if this is a reference file
                if not mrs_tmp.endswith("_ref.nii.gz") and original_mrs_file and os.path.isfile(original_mrs_file):
                    # Rename the original file in-place by adding .7 extension
                    original_dir = os.path.dirname(original_mrs_file)
                    original_filename = os.path.basename(original_mrs_file)
                    mrs_renamed_file = os.path.join(original_dir, f"{os.path.splitext(original_filename)[0]}.7")
                    
                    # Security check: ensure target file doesn't already exist
                    if os.path.exists(mrs_renamed_file):
                        print(f"Warning: Target file {mrs_renamed_file} already exists. Skipping rename to avoid overwriting.")
                    else:
                        print(f"Rename original file in-place: {original_mrs_file} -> {mrs_renamed_file}")
                        safe_move(original_mrs_file, mrs_renamed_file)
                elif mrs_tmp.endswith("_ref.nii.gz"):
                    print(f"Skipping rename for reference file: {mrs_tmp}")
                else:
                    print(f"Warning: Could not find original file for {mrs_tmp}")

                safe_move(mrs_tmp, os.path.join(output_dir, mrs_fn))
                safe_move(json_tmp, os.path.join(output_dir, json_fn))
