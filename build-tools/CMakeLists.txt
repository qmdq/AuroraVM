cmake_minimum_required(VERSION 3.22.1)
project(aurora_display LANGUAGES C)

if(CMAKE_HOST_WIN32)
    set(AURORA_SHADER_HOST windows-x86_64)
else()
    set(AURORA_SHADER_HOST linux-x86_64)
endif()
find_program(AURORA_GLSLC_EXECUTABLE NAMES glslc
    HINTS "${ANDROID_NDK}/shader-tools/${AURORA_SHADER_HOST}")

set(AURORA_VERTEX_HEADER ${CMAKE_CURRENT_BINARY_DIR}/aurora_vertex.h)
set(AURORA_FRAGMENT_HEADER ${CMAKE_CURRENT_BINARY_DIR}/aurora_fragment.h)
add_custom_command(
    OUTPUT ${AURORA_VERTEX_HEADER}
    COMMAND ${AURORA_GLSLC_EXECUTABLE} --target-env=vulkan1.1 -mfmt=c
            -o ${AURORA_VERTEX_HEADER} ${CMAKE_CURRENT_SOURCE_DIR}/aurora_vertex.vert
    DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/aurora_vertex.vert
)
add_custom_command(
    OUTPUT ${AURORA_FRAGMENT_HEADER}
    COMMAND ${AURORA_GLSLC_EXECUTABLE} --target-env=vulkan1.1 -mfmt=c
            -o ${AURORA_FRAGMENT_HEADER} ${CMAKE_CURRENT_SOURCE_DIR}/aurora_fragment.frag
    DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/aurora_fragment.frag
)
add_custom_target(aurora_shaders DEPENDS
    ${AURORA_VERTEX_HEADER} ${AURORA_FRAGMENT_HEADER})

foreach(stage vert frag)
    add_custom_command(
        OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/guest_gpu_${stage}.h
        COMMAND ${AURORA_GLSLC_EXECUTABLE} --target-env=vulkan1.1 -mfmt=c
                -o ${CMAKE_CURRENT_BINARY_DIR}/guest_gpu_${stage}.h
                ${CMAKE_CURRENT_SOURCE_DIR}/guest_gpu.${stage}
        DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/guest_gpu.${stage}
    )
endforeach()
add_custom_target(aurora_guest_shaders DEPENDS
    ${CMAKE_CURRENT_BINARY_DIR}/guest_gpu_vert.h
    ${CMAKE_CURRENT_BINARY_DIR}/guest_gpu_frag.h)

add_library(aurora_display SHARED aurora_display.c aurora_vulkan.c)
add_dependencies(aurora_display aurora_shaders aurora_guest_shaders)
target_include_directories(aurora_display PRIVATE ${CMAKE_CURRENT_BINARY_DIR})

find_library(android-lib android)
find_library(log-lib log)
find_library(nativewindow-lib nativewindow)
find_library(vulkan-lib vulkan)

target_link_libraries(aurora_display PRIVATE
    ${android-lib}
    ${log-lib}
    ${nativewindow-lib}
    ${vulkan-lib}
)
