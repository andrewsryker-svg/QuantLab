cmake_minimum_required(VERSION 3.20)

project(QuantLab VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(quantlab_engine
    cpp-engine/src/monte_carlo.cpp
)
target_include_directories(quantlab_engine
    PUBLIC cpp-engine/include
)

if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU")
    target_compile_options(quantlab_engine PRIVATE
        -Wall -Wextra -Wpedantic
    )
endif()

add_executable(quantlab
    cpp-engine/src/main.cpp
)
target_link_libraries(quantlab PRIVATE quantlab_engine)

include(CTest)
if(BUILD_TESTING)
    add_executable(quantlab_tests
        cpp-engine/tests/test_monte_carlo.cpp
    )
    target_link_libraries(quantlab_tests PRIVATE quantlab_engine)
    if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU")
        target_compile_options(quantlab_tests PRIVATE
            -Wall -Wextra -Wpedantic
        )
    endif()
    add_test(NAME monte_carlo COMMAND quantlab_tests)
endif()
