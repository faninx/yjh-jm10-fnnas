#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Adapt RK3588 multimedia nodes from the matching official fnOS DTB."""

import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile


def cells(data):
    return list(struct.unpack(f">{len(data) // 4}I", data))


def pack_cells(values):
    return struct.pack(f">{len(values)}I", *values)


def read_tree(path):
    """Read raw FDT properties so even non-string vendor values are retained."""
    data = Path(path).read_bytes()
    magic, _, offset, strings_offset, *_ = struct.unpack_from(">10I", data)
    if magic != 0xD00DFEED:
        raise ValueError(f"Invalid DTB: {path}")
    tree = {}
    names = []
    while True:
        token = struct.unpack_from(">I", data, offset)[0]
        offset += 4
        if token == 1:  # FDT_BEGIN_NODE
            end = data.index(b"\0", offset)
            names.append(data[offset:end].decode())
            tree["/".join(names) or "/"] = {}
            offset = (end + 4) & ~3
        elif token == 2:  # FDT_END_NODE
            names.pop()
        elif token == 3:  # FDT_PROP
            size, name_offset = struct.unpack_from(">II", data, offset)
            offset += 8
            name_start = strings_offset + name_offset
            name = data[name_start:data.index(b"\0", name_start)].decode()
            tree["/".join(names) or "/"][name] = data[offset:offset + size]
            offset = (offset + size + 3) & ~3
        elif token == 4:  # FDT_NOP
            continue
        elif token == 9:  # FDT_END
            return tree
        else:
            raise ValueError(f"Invalid FDT token {token} in {path}")


def phandles(tree):
    return {cells(props["phandle"])[0]: path
            for path, props in tree.items() if "phandle" in props}


def put(dtb, path, name, value):
    # Byte writes preserve FDT strings, cell arrays and empty boolean properties.
    subprocess.run(["fdtput", "-t", "bx", str(dtb), path, name,
                    *(f"{byte:x}" for byte in value)], check=True)


def patch_media(input_dtb, donor_dtb, output_dtb):
    base = read_tree(input_dtb)
    donor = read_tree(donor_dtb)
    if base["/"]["compatible"] != b"yijiahe,jm10\0rockchip,rk3588\0":
        raise ValueError("Expected a JM10 DTB")
    if not donor["/"]["compatible"].endswith(b"rockchip,rk3588\0"):
        raise ValueError("Expected an official RK3588 donor DTB")

    # Official fnOS bindings: vendor MPP video acceleration, RGA and NPU.
    copy_paths = [
        "/npu@fdab0000", "/iommu@fdab9000",
        "/npu@fdac0000", "/iommu@fdaca000",
        "/npu@fdad0000", "/iommu@fdada000",
        "/rga@fdb80000", "/rga@fdb60000", "/iommu@fdb60f00",
        "/rga@fdb70000", "/iommu@fdb70f00",
        "/mpp-srv", "/vepu@fdb50000", "/vdpu@fdb50400", "/iommu@fdb50800",
        "/jpegd@fdb90000", "/iommu@fdb90480", "/jpege-ccu",
        "/jpege-core@fdba0000", "/iommu@fdba0800",
        "/jpege-core@fdba4000", "/iommu@fdba4800",
        "/jpege-core@fdba8000", "/iommu@fdba8800",
        "/jpege-core@fdbac000", "/iommu@fdbac800",
        "/iep@fdbb0000", "/iommu@fdbb0800",
        "/rkvenc-ccu", "/rkvenc-core@fdbd0000", "/iommu@fdbdf000",
        "/rkvenc-core@fdbe0000", "/iommu@fdbef000",
        "/rkvdec-ccu@fdc30000", "/rkvdec-core@fdc38000", "/iommu@fdc38700",
        "/rkvdec-core@fdc48000", "/iommu@fdc48700",
        "/av1d@fdc70000", "/iommu@fdca0000",
        "/syscon@fd5a2000", "/efuse@fecc0000/npu-opp-info@55",
        "/efuse@fecc0000/venc-opp-info@67",
        "/efuse@fecc0000/specification-serial-number@6",
        "/efuse@fecc0000/customer-demand@22",
        "/npu-opp-table", "/venc-opp-table",
    ]
    copy_paths.extend(path for path in donor if path.startswith("/npu-opp-table/"))
    copy_paths.extend(path for path in donor if path.startswith("/venc-opp-table/"))
    if missing := set(copy_paths) - donor.keys():
        raise ValueError(f"Official donor lacks required nodes: {sorted(missing)}")

    # The JM10 vendor BSP explicitly enables these legacy encoder/image
    # processing blocks. The official donor leaves them disabled.
    for path in ("/vepu@fdb50000", "/iep@fdbb0000", "/iommu@fdbb0800"):
        donor[path]["status"] = b"okay\0"

    # Do not bind the mainline codec drivers to the same registers/interrupts.
    disable_paths = [
        "/video-codec@fdb50000", "/video-codec@fdba0000",
        "/video-codec@fdba4000", "/video-codec@fdba8000",
        "/video-codec@fdbac000", "/video-codec@fdc38000",
        "/video-codec@fdc40000", "/iommu@fdc40700",
        "/video-codec@fdc70000",
    ]

    base_symbols = base["/__symbols__"]
    def symbol(name):
        return base_symbols[name].rstrip(b"\0").decode()

    # SRAM regions are named differently in mainline. They have identical
    # register ranges. Supplies must reference the actual JM10 PMIC regulators.
    path_map = {
        "/sram@ff001000/rkvdec-sram@0": symbol("vdec0_sram"),
        "/sram@ff001000/rkvdec-sram@78000": symbol("vdec1_sram"),
    }
    donor_handles = phandles(donor)
    npu_supply = symbol("vdd_npu_s0")
    venc_supply = symbol("vdd_vdenc_s0")
    for property_name in ("rknpu-supply", "mem-supply"):
        path_map[donor_handles[cells(donor["/npu@fdab0000"][property_name])[0]]] = npu_supply
    for node in ("/rkvenc-core@fdbd0000", "/rkvenc-core@fdbe0000"):
        for property_name in ("venc-supply", "mem-supply"):
            path_map[donor_handles[cells(donor[node][property_name])[0]]] = venc_supply

    # Confirm donor and JM10 SRAM ranges and the NPU voltage bounds.
    for source, target in path_map.items():
        if source.startswith("/sram@"):
            assert donor[source]["reg"] == base[target]["reg"], f"SRAM mismatch: {target}"
    for table, supply in (("/npu-opp-table", npu_supply), ("/venc-opp-table", venc_supply)):
        min_uv = cells(base[supply]["regulator-min-microvolt"])[0]
        max_uv = cells(base[supply]["regulator-max-microvolt"])[0]
        for path in copy_paths:
            if path.startswith(f"{table}/"):
                for name, value in donor[path].items():
                    if name.startswith("opp-microvolt") and not all(
                            min_uv <= uv <= max_uv for uv in cells(value)):
                        raise ValueError(f"Voltage outside JM10 regulator range: {path}")

    # The second encoder's official DTB has a clock-names typo.
    encoder_iommu = donor["/iommu@fdbef000"]
    if "clock-names" not in encoder_iommu and "lock-names" in encoder_iommu:
        encoder_iommu["clock-names"] = encoder_iommu.pop("lock-names")

    base_handles = phandles(base)
    target_handles = {path: handle for handle, path in base_handles.items()}
    next_handle = max(base_handles) + 1
    tracked_handles = {}
    def allocate_handle(path):
        nonlocal next_handle
        if path not in target_handles:
            target_handles[path] = next_handle
            next_handle += 1
        tracked_handles[path] = target_handles[path]
        return target_handles[path]

    def target_handle(donor_handle):
        source_path = donor_handles[donor_handle]
        path = path_map.get(source_path, source_path)
        if path not in base and path not in copy_paths:
            raise ValueError(f"Unmapped donor phandle target: {source_path}")
        return allocate_handle(path)

    # Phandles occupy the first cell of each resource specifier. Other cells
    # are clock/reset IDs, domain indices or IOMMU arguments, not phandles.
    specifiers = {
        "clocks": "#clock-cells", "assigned-clocks": "#clock-cells",
        "rockchip,opp-clocks": "#clock-cells", "resets": "#reset-cells",
        "power-domains": "#power-domain-cells", "iommus": "#iommu-cells",
    }
    references = {"rockchip,srv", "rockchip,ccu", "rockchip,sram",
                  "rockchip,grf", "operating-points-v2", "nvmem-cells"}

    def remap(name, data):
        if name in specifiers:
            values = cells(data)
            pos = 0
            while pos < len(values):
                old_handle = values[pos]
                source_path = donor_handles[old_handle]
                nargs = cells(donor[source_path][specifiers[name]])[0]
                target_path = path_map.get(source_path, source_path)
                provider = base.get(target_path, donor.get(source_path))
                if cells(provider[specifiers[name]])[0] != nargs:
                    raise ValueError(f"Resource cell mismatch: {source_path}")
                values[pos] = target_handle(old_handle)
                pos += 1 + nargs
            if pos != len(values):
                raise ValueError(f"Truncated {name} property")
            return pack_cells(values)
        if name in references or name.endswith("-supply"):
            return pack_cells([target_handle(handle) for handle in cells(data)])
        return data

    updates = {}
    for path in copy_paths:
        properties = donor[path]
        if "phandle" in properties:
            target_handle(cells(properties["phandle"])[0])
        updates[path] = {name: remap(name, value) for name, value in properties.items()
                         if name not in ("phandle", "linux,phandle")}

    # The encoder driver expects an OPP even though the donor lacks a link
    # from its encoder cores. Use the official VENC table on JM10's VENC rail.
    venc_opp = pack_cells([allocate_handle("/venc-opp-table")])
    for path in ("/rkvenc-core@fdbd0000", "/rkvenc-core@fdbe0000"):
        updates[path]["operating-points-v2"] = venc_opp

    # All references were resolved before touching the output. Preserve the
    # existing base phandles so unrelated nodes and symbols stay valid.
    output = Path(output_dtb)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp_dir:
        dtb = Path(temp_dir) / "media.dtb"
        dtb.write_bytes(Path(input_dtb).read_bytes())
        # libfdt inserts each new sibling before the existing ones. Reverse
        # creation within each depth so CCU devices precede their video cores
        # in the final tree, as required by the vendor drivers' probe order.
        for depth in sorted({path.count("/") for path in copy_paths}):
            for path in reversed(copy_paths):
                if path.count("/") == depth and path not in base:
                    subprocess.run(["fdtput", "-c", str(dtb), path], check=True)
        for path, handle in tracked_handles.items():
            if path not in base or "phandle" not in base[path]:
                put(dtb, path, "phandle", pack_cells([handle]))
        for path, props in updates.items():
            for name in base.get(path, {}).keys() - props.keys() - {"phandle", "linux,phandle"}:
                subprocess.run(["fdtput", "-d", str(dtb), path, name], check=True)
            for name, value in props.items():
                put(dtb, path, name, value)
        for path in disable_paths:
            if path in base:
                put(dtb, path, "status", b"disabled\0")

        # Validate copied properties and ensure unrelated nodes were preserved.
        result = read_tree(dtb)
        for path, props in updates.items():
            for name, value in props.items():
                assert result[path][name] == value, f"Property verification failed: {path}/{name}"
        for path in base.keys() - updates.keys() - set(disable_paths) - tracked_handles.keys():
            assert result[path] == base[path], f"Unrelated node changed: {path}"
        os.chmod(dtb, 0o644)
        os.replace(dtb, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dtb", help="JM10 GPU-patched base DTB")
    parser.add_argument("donor_dtb", help="official fnOS RK3588 CM3588 NAS DTB")
    parser.add_argument("output_dtb")
    args = parser.parse_args()
    patch_media(args.input_dtb, args.donor_dtb, args.output_dtb)
